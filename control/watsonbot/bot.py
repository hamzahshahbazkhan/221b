"""Minimal Telegram frontend for watsond."""

from __future__ import annotations

import asyncio
import html
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


WATSOND_URL = os.environ.get("WATSOND_URL", "http://127.0.0.1:8765").rstrip("/")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_IDS = {
    int(value.strip())
    for value in os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "").split(",")
    if value.strip().isdigit()
}


def format_result(path: str, result: dict) -> str:
    """Turn API responses into concise messages for Telegram."""

    route = path.split("?", 1)[0]

    if route == "/health":
        return (
            "<b>Watson health</b>\n"
            f"Status: <b>{html.escape(str(result.get('status', 'unknown')))}</b>\n"
            f"Service: {html.escape(str(result.get('service', 'unknown')))}\n"
            f"Checked: {html.escape(str(result.get('time', 'unknown')))}"
        )

    if route == "/services":
        lines = ["<b>Watson services</b>"]
        for name, containers in result.get("services", {}).items():
            lines.append(f"\n<b>{html.escape(name)}</b>")
            if not containers:
                lines.append("  No containers found (stopped or not created)")
                continue
            for container in containers:
                lines.extend(
                    [
                        f"  <b>{html.escape(str(container.get('name', 'unknown')))}</b>",
                        f"  Service: {html.escape(str(container.get('service', 'unknown')))}",
                        f"  State: {html.escape(str(container.get('state', 'unknown')))}",
                        f"  Health: {html.escape(str(container.get('health') or 'not configured'))}",
                        f"  Status: {html.escape(str(container.get('status', 'unknown')))}",
                    ]
                )
        return "\n".join(lines)

    if route == "/audit":
        events = result.get("events", [])
        if not events:
            return "<b>Watson audit</b>\nAudit log is empty."
        lines = ["<b>Watson audit</b>"]
        for event in events:
            outcome = "success" if event.get("success") else "failed"
            lines.extend(
                [
                    f"\n<b>Event {html.escape(str(event.get('id', 'unknown')))}</b>",
                    f"Time: {html.escape(str(event.get('created_at', 'unknown')))}",
                    f"Actor: {html.escape(str(event.get('actor', 'unknown')))}",
                    f"Action: {html.escape(str(event.get('action', 'unknown')))}",
                    f"Service: {html.escape(str(event.get('service') or 'system'))}",
                    f"Result: {outcome}",
                    f"Detail: {html.escape(str(event.get('detail', '')))}",
                ]
            )
        return "\n".join(lines)

    if "service" in result and "action" in result:
        return (
            "<b>Watson action completed</b>\n"
            f"Service: {html.escape(str(result['service']))}\n"
            f"Action: {html.escape(str(result['action']))}\n"
            f"Verified state: <b>{html.escape(str(result.get('state', 'unknown')))}</b>"
        )

    return "\n".join(
        f"<b>{html.escape(str(key))}</b>: {html.escape(str(value))}"
        for key, value in result.items()
    )


def split_messages(text: str, limit: int = 3800) -> list[str]:
    """Split detailed Telegram output without cutting a line in half."""

    messages: list[str] = []
    current: list[str] = []
    current_length = 0
    for line in text.splitlines():
        addition = len(line) + (1 if current else 0)
        if current and current_length + addition > limit:
            messages.append("\n".join(current))
            current = []
            current_length = 0
        current.append(line)
        current_length += len(line) + (1 if len(current) > 1 else 0)
    if current:
        messages.append("\n".join(current))
    return messages or [""]


def api_request(
    path: str,
    method: str = "GET",
    extra_headers: dict[str, str] | None = None,
) -> dict:
    token = os.environ.get("WATSON_TELEGRAM_TOKEN") or os.environ.get("WATSON_API_TOKEN", "")
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if extra_headers:
        headers.update(extra_headers)
    request = Request(
        f"{WATSOND_URL}{path}",
        method=method,
        headers=headers,
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("detail", str(exc.reason))
        except (ValueError, AttributeError):
            detail = str(exc.reason)
        raise RuntimeError(f"watsond HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"watsond unavailable: {exc.reason}") from exc


async def allowed(update: Update) -> bool:
    user = update.effective_user
    if user and user.id in ALLOWED_USER_IDS:
        return True
    if update.effective_message:
        await update.effective_message.reply_text("Not authorized.")
    return False


async def reply_json(
    update: Update,
    path: str,
    method: str = "GET",
    extra_headers: dict[str, str] | None = None,
) -> None:
    if not await allowed(update):
        return
    try:
        result = await asyncio.to_thread(api_request, path, method, extra_headers)
        if update.effective_message:
            for message in split_messages(format_result(path, result)):
                await update.effective_message.reply_text(message, parse_mode="HTML")
    except RuntimeError as exc:
        if update.effective_message:
            await update.effective_message.reply_text(f"Error: {exc}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    await update.effective_message.reply_text(
        "/health — daemon health\n"
        "/services — stack status\n"
        "/service start|stop <name> — change a stack\n"
        "/restart <name> — restart an allowlisted stack\n"
        "/audit [N] — recent actions (default: 10)"
    )


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply_json(update, "/health")


async def services(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply_json(update, "/services")


async def audit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) > 1:
        await update.effective_message.reply_text("Usage: /audit [1-200]")
        return
    limit = 10
    if context.args:
        try:
            limit = int(context.args[0])
        except ValueError:
            await update.effective_message.reply_text("Usage: /audit [1-200]")
            return
        if not 1 <= limit <= 200:
            await update.effective_message.reply_text("Usage: /audit [1-200]")
            return
    await reply_json(update, f"/audit?limit={limit}")


async def restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("Usage: /restart nextcloud|immich|memos|kavita|local_ai")
        return
    await reply_json(update, f"/services/{context.args[0]}/restart", method="POST")


async def service(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 2 or context.args[0] not in {"start", "stop"}:
        await update.effective_message.reply_text(
            "Usage: /service start|stop nextcloud|immich|memos|kavita|local_ai"
        )
        return
    action, name = context.args
    headers = {"X-Watson-Confirm": f"stop {name}"} if action == "stop" else None
    await reply_json(
        update,
        f"/services/{name}/{action}",
        method="POST",
        extra_headers=headers,
    )


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(
        [
            ("start", "show Watson commands"),
            ("health", "check Watson health"),
            ("services", "show stack status"),
            ("service", "start or stop a stack"),
            ("restart", "restart an allowlisted stack"),
            ("audit", "show recent actions"),
        ]
    )


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    if not ALLOWED_USER_IDS:
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is not set")

    application = Application.builder().token(TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(CommandHandler("health", health))
    application.add_handler(CommandHandler("services", services))
    application.add_handler(CommandHandler("audit", audit))
    application.add_handler(CommandHandler("restart", restart))
    application.add_handler(CommandHandler("service", service))
    application.run_polling()


if __name__ == "__main__":
    main()
