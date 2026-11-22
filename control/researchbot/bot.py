"""Telegram front end for research jobs.

The bot never runs the agent. It enqueues jobs, reports progress when asked,
and posts one message per finished job, including failures.
"""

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
TOKEN = os.environ.get("TELEGRAM_RESEARCH_BOT_TOKEN", "")
STOP_WORDS = {"-c", "--category"}

ALLOWED_USER_IDS = {
    int(value.strip())
    for value in os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "").split(",")
    if value.strip().isdigit()
}

COMMANDS = [
    ("shallow", "quick note, 1-2 minutes"),
    ("deep", "researched note, 4-8 minutes"),
    ("verydeep", "long researched note"),
    ("status", "show one job"),
    ("list", "show recent jobs"),
    ("open", "show a job's result"),
    ("help", "show these commands"),
]

LEVELS = {"shallow": "shallow", "deep": "deep", "verydeep": "verydeep"}


def api(path: str, method: str = "GET", payload: dict | None = None) -> dict:
    token = os.environ.get("WATSON_RESEARCH_TOKEN", "")
    if not token:
        raise RuntimeError("WATSON_RESEARCH_TOKEN is not set")
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{WATSOND_URL}{path}", method=method, headers=headers, data=body)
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


def parse_request(args: list[str]) -> tuple[str, str]:
    """Split ``[-c category] question...`` into category and prompt."""

    category = "inbox"
    words: list[str] = []
    index = 0
    while index < len(args):
        if args[index] in STOP_WORDS:
            if index + 1 >= len(args):
                raise ValueError("missing category after -c")
            category = args[index + 1]
            index += 2
            continue
        words.append(args[index])
        index += 1
    prompt = " ".join(words).strip()
    if not prompt:
        raise ValueError("missing question")
    return category, prompt


def format_job(job: dict) -> str:
    identifier = html.escape(str(job.get("id", "?")))
    kind = html.escape(str(job.get("kind", "")))
    category = html.escape(str(job.get("category", "")))
    status = str(job.get("status", "?"))
    lines = [
        f"<b>Research {html.escape(status)}</b>",
        f"<code>{identifier}</code> · {kind} · {category}",
        html.escape(str(job.get("prompt", ""))[:200]),
    ]
    if job.get("url"):
        lines.append(f'<a href="{html.escape(str(job["url"]))}">Open the note</a>')
    elif job.get("detail"):
        lines.append(html.escape(str(job["detail"])[:300]))
    return "\n".join(lines)


async def allowed(update: Update) -> bool:
    user = update.effective_user
    if user and user.id in ALLOWED_USER_IDS:
        return True
    if update.effective_message:
        await update.effective_message.reply_text("Not authorized.")
    return False


async def enqueue(update: Update, level: str) -> None:
    if not await allowed(update):
        return
    message = update.effective_message
    try:
        category, prompt = parse_request(list(update.effective_message.text.split()[1:]))
    except ValueError as exc:
        await message.reply_text(f"{exc}. Usage: /{level} [-c category] question")
        return
    try:
        job = await asyncio.to_thread(
            api,
            "/jobs",
            "POST",
            {
                "role": "research",
                "kind": level,
                "category": category,
                "prompt": prompt,
                "chat_id": update.effective_chat.id,
            },
        )
    except RuntimeError as exc:
        await message.reply_text(f"Error: {exc}")
        return
    await message.reply_text(
        f"Queued <code>{html.escape(job['id'])}</code> · {level} · "
        f"{html.escape(category)}\nI will message you when it is done.",
        parse_mode="HTML",
    )


async def shallow(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    await enqueue(update, "shallow")


async def deep(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    await enqueue(update, "deep")


async def verydeep(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    await enqueue(update, "verydeep")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("Usage: /status <id>")
        return
    try:
        job = await asyncio.to_thread(api, f"/jobs/{context.args[0]}")
    except RuntimeError as exc:
        await update.effective_message.reply_text(f"Error: {exc}")
        return
    await update.effective_message.reply_text(format_job(job), parse_mode="HTML")


async def list_jobs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    limit = 10
    if context.args:
        try:
            limit = max(1, min(50, int(context.args[0])))
        except ValueError:
            await update.effective_message.reply_text("Usage: /list [1-50]")
            return
    try:
        payload = await asyncio.to_thread(api, f"/jobs?limit={limit}")
    except RuntimeError as exc:
        await update.effective_message.reply_text(f"Error: {exc}")
        return
    jobs = payload.get("jobs", [])
    if not jobs:
        await update.effective_message.reply_text("No jobs yet.")
        return
    lines = ["<b>Recent jobs</b>"]
    for job in jobs:
        lines.append(
            f"<code>{html.escape(str(job['id']))}</code> {html.escape(str(job['kind']))} "
            f"{html.escape(str(job['status']))} · {html.escape(str(job['category']))}"
        )
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")


async def open_job(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("Usage: /open <id>")
        return
    try:
        job = await asyncio.to_thread(api, f"/jobs/{context.args[0]}")
    except RuntimeError as exc:
        await update.effective_message.reply_text(f"Error: {exc}")
        return
    await update.effective_message.reply_text(format_job(job), parse_mode="HTML")


async def start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    await update.effective_message.reply_text(
        "/shallow <question> — quick note\n"
        "/deep <question> — researched note\n"
        "/verydeep <question> — long researched note\n"
        "/status <id> — one job\n"
        "/list [N] — recent jobs\n"
        "/open <id> — show a result\n\n"
        "Add -c hobby/cubing/f2l before the question to file it in a category."
    )


async def notify_loop(application: Application) -> None:
    """Announce finished jobs once, even across bot restarts."""

    while True:
        try:
            payload = await asyncio.to_thread(api, "/jobs?limit=20")
            for job in payload.get("jobs", []):
                if job.get("notified") or job.get("status") not in ("done", "failed"):
                    continue
                chat_id = job.get("chat_id") or 0
                if not chat_id:
                    continue
                await application.bot.send_message(
                    chat_id, format_job(job), parse_mode="HTML"
                )
                await asyncio.to_thread(api, f"/jobs/{job['id']}/ack", "POST", {})
        except Exception:  # a network blip must not stop notifications
            pass
        await asyncio.sleep(5)


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(COMMANDS)
    asyncio.create_task(notify_loop(application))


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_RESEARCH_BOT_TOKEN is not set")
    if not ALLOWED_USER_IDS:
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is not set")

    application = (
        Application.builder().token(TOKEN).post_init(post_init).build()
    )
    for name, handler in (
        ("start", start),
        ("help", start),
        ("shallow", shallow),
        ("deep", deep),
        ("verydeep", verydeep),
        ("status", status),
        ("list", list_jobs),
        ("open", open_job),
    ):
        application.add_handler(CommandHandler(name, handler))
    application.run_polling()


if __name__ == "__main__":
    main()
