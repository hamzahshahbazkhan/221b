"""Read-only Telegram bot for Grafana alerts.

Grafana sends the notifications; this bot answers questions about them. It never
changes alerts and never touches the control plane.
"""

from __future__ import annotations

import base64
import html
import json
import os
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


TOKEN = os.environ.get("TELEGRAM_ALERTS_BOT_TOKEN", "")
GRAFANA_URL = (
    os.environ.get("GRAFANA_URL")
    or f"http://{os.environ.get('TAILSCALE_IP', '127.0.0.1')}:3000"
).rstrip("/")
GRAFANA_API_TOKEN = os.environ.get("GRAFANA_API_TOKEN", "")
GRAFANA_ADMIN_PASSWORD = os.environ.get("GRAFANA_ADMIN_PASSWORD", "")

ALLOWED_USER_IDS = {
    int(value.strip())
    for value in os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "").split(",")
    if value.strip().isdigit()
}

COMMANDS = [
    ("start", "what this bot does"),
    ("status", "firing and pending alerts"),
    ("test", "send a test message"),
]


def _headers() -> dict[str, str]:
    token = os.environ.get("GRAFANA_API_TOKEN", GRAFANA_API_TOKEN)
    password = os.environ.get("GRAFANA_ADMIN_PASSWORD", GRAFANA_ADMIN_PASSWORD)
    if token:
        return {"Authorization": f"Bearer {token}"}
    if password:
        basic = base64.b64encode(f"admin:{password}".encode()).decode()
        return {"Authorization": f"Basic {basic}"}
    raise RuntimeError("no Grafana credentials configured")


def fetch_alerts() -> list[dict]:
    request = Request(
        f"{GRAFANA_URL}/api/alertmanager/grafana/api/v2/alerts",
        headers={"Accept": "application/json", **_headers()},
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"grafana HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"grafana unavailable: {exc.reason}") from exc


def _age(started: str) -> str:
    try:
        started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    seconds = int((datetime.now(timezone.utc) - started_at).total_seconds())
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def format_alerts(alerts: list[dict]) -> str:
    if not alerts:
        return "<b>Alerts</b>\nNothing firing."
    lines = [f"<b>Alerts</b> · {len(alerts)} active"]
    for alert in alerts[:15]:
        labels = alert.get("labels", {})
        name = html.escape(labels.get("alertname", "unknown"))
        severity = html.escape(labels.get("severity", ""))
        target = labels.get("service") or labels.get("instance") or ""
        age = _age(alert.get("startsAt", ""))
        detail = " · ".join(part for part in (severity, html.escape(str(target)) if target else "", age) if part)
        lines.append(f"• <b>{name}</b>" + (f" — {detail}" if detail else ""))
        summary = alert.get("annotations", {}).get("summary")
        if summary:
            lines.append(f"  {html.escape(summary)[:160]}")
    if len(alerts) > 15:
        lines.append(f"… and {len(alerts) - 15} more")
    return "\n".join(lines)


async def allowed(update: Update) -> bool:
    user = update.effective_user
    if user and user.id in ALLOWED_USER_IDS:
        return True
    if update.effective_message:
        await update.effective_message.reply_text("Not authorized.")
    return False


async def start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    await update.effective_message.reply_text(
        "Grafana alert bot. Alerts are sent by Grafana; this bot answers "
        "questions about them.\n\n"
        "/status — firing and pending alerts\n"
        "/test — send a test message\n"
        "/help — this text\n\n"
        f"Dashboards: {GRAFANA_URL}"
    )


async def status(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    try:
        alerts = fetch_alerts()
    except RuntimeError as exc:
        await update.effective_message.reply_text(f"Error: {exc}")
        return
    await update.effective_message.reply_text(format_alerts(alerts), parse_mode="HTML")


async def test(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    if not await allowed(update):
        return
    await update.effective_message.reply_text(
        "Delivery works. This message came from the bot, not from Grafana.\n"
        "To test the alerting path, stop a low-impact stack and wait five minutes."
    )


HANDLERS = (
    ("start", start),
    ("help", start),
    ("status", status),
    ("test", test),
)


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(COMMANDS)


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_ALERTS_BOT_TOKEN is not set")
    if not ALLOWED_USER_IDS:
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is not set")

    application = Application.builder().token(TOKEN).post_init(post_init).build()
    for name, handler in HANDLERS:
        application.add_handler(CommandHandler(name, handler))
    application.run_polling()


if __name__ == "__main__":
    main()
