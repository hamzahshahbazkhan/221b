"""Minimal Telegram frontend for watsond."""

from __future__ import annotations

import asyncio
import html
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


WATSOND_URL = os.environ.get("WATSOND_URL", "http://127.0.0.1:8765").rstrip("/")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
STOP_CONFIRM_SECONDS = 60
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

    if route == "/system/disk":
        lines = ["<b>Watson disk</b>"]
        for entry in result.get("filesystems", []):
            label = html.escape(str(entry.get("path", "unknown")))
            if "error" in entry:
                lines.append(
                    f"<b>{label}</b> unavailable: {html.escape(str(entry['error']))}"
                )
                continue
            total = entry.get("total_bytes", 0) / 1024**3
            used = entry.get("used_bytes", 0) / 1024**3
            free = entry.get("free_bytes", 0) / 1024**3
            lines.append(
                f"<b>{label}</b> {used:.0f}/{total:.0f} GB "
                f"({entry.get('used_percent', 0)}%) · {free:.0f} GB free"
            )
        docker = result.get("docker") or {}
        if not docker.get("available"):
            lines.append(
                "<b>Docker</b> unavailable: "
                f"{html.escape(str(docker.get('error', 'unknown')))}"
            )
        else:
            images = docker.get("images", {})
            lines.append(
                "<b>Docker</b> "
                f"{html.escape(str(images.get('size', 'unknown')))} images, "
                f"{html.escape(str(images.get('reclaimable', 'unknown')))} reclaimable"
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
    token = os.environ.get("WATSON_TELEGRAM_TOKEN", "")
    if not token:
        raise RuntimeError("WATSON_TELEGRAM_TOKEN is not set")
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
        timeout = float(os.environ.get("WATSON_TIMEOUT_SECONDS", "120"))
    except ValueError:
        timeout = 120.0
    try:
        with urlopen(request, timeout=max(5.0, timeout)) as response:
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
        "/disk — disk and Docker usage\n"
        "/service start <name> — start a stack\n"
        "/service stop <name> — request a confirmed stop\n"
        "/confirm stop <name> — confirm a pending stop (60 seconds)\n"
        "/restart <name> — restart a stack (names: /services)\n"
        "/audit [N] — recent actions (default: 10)"
    )


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply_json(update, "/health")


async def services(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply_json(update, "/services")


async def disk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply_json(update, "/system/disk")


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
        await update.effective_message.reply_text(
            "Usage: /restart <name> (run /services for names)"
        )
        return
    await reply_json(update, f"/services/{context.args[0]}/restart", method="POST")


async def service(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 2 or context.args[0] not in {"start", "stop"}:
        await update.effective_message.reply_text(
            "Usage: /service start|stop <name> (run /services for names)"
        )
        return
    action, name = context.args
    if action == "stop":
        context.user_data["pending_stop"] = {
            "service": name,
            "expires": time.monotonic() + STOP_CONFIRM_SECONDS,
        }
        await update.effective_message.reply_text(
            f"Stopping <b>{html.escape(name)}</b> requires a second step.\n"
            f"Send <code>/confirm stop {html.escape(name)}</code> within "
            f"{STOP_CONFIRM_SECONDS} seconds.",
            parse_mode="HTML",
        )
        return
    await reply_json(update, f"/services/{name}/{action}", method="POST")


async def confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 2 or context.args[0] != "stop":
        await update.effective_message.reply_text("Usage: /confirm stop <name>")
        return
    name = context.args[1]
    pending = context.user_data.pop("pending_stop", None)
    if (
        not pending
        or pending.get("service") != name
        or time.monotonic() > pending.get("expires", 0)
    ):
        await update.effective_message.reply_text(
            "No matching stop request. Start again with /service stop <name>."
        )
        return
    await reply_json(
        update,
        f"/services/{name}/stop",
        method="POST",
        extra_headers={"X-Watson-Confirm": f"stop {name}"},
    )


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(
        [
            ("start", "show Watson commands"),
            ("health", "check Watson health"),
            ("services", "show stack status"),
            ("service", "start or stop a stack"),
            ("confirm", "confirm a pending stop"),
            ("restart", "restart an allowlisted stack"),
            ("audit", "show recent actions"),
        ]
    )


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    if not ALLOWED_USER_IDS:
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is not set")
    if not os.environ.get("WATSON_TELEGRAM_TOKEN"):
        raise SystemExit("WATSON_TELEGRAM_TOKEN is not set")

    application = Application.builder().token(TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(CommandHandler("health", health))
    application.add_handler(CommandHandler("services", services))
    application.add_handler(CommandHandler("disk", disk))
    application.add_handler(CommandHandler("audit", audit))
    application.add_handler(CommandHandler("restart", restart))
    application.add_handler(CommandHandler("service", service))
    application.add_handler(CommandHandler("confirm", confirm))
    application.run_polling()


if __name__ == "__main__":
    main()
