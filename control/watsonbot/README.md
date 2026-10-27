# watsonbot

This is the first Telegram frontend. It talks to `watsond`; it does not run
Docker or shell commands directly.

Set these environment variables before starting it:

```bash
export TELEGRAM_BOT_TOKEN='token-from-botfather'
export TELEGRAM_ALLOWED_USER_IDS='123456789'
export WATSON_TELEGRAM_TOKEN='your-telegram-client-token'
export WATSOND_URL='http://127.0.0.1:8765'
```

Install and run:

```bash
.venv/bin/pip install -r control/watsonbot/requirements.txt
.venv/bin/python -m control.watsonbot.bot
```

Available commands are `/health`, `/services`, `/service start <name>`,
`/service stop <name>`, `/confirm stop <name>`, `/restart <name>`, and
`/audit`. Stopping is a two-step operation: `/service stop` creates a
60-second pending request and `/confirm stop` executes it. The daemon also
requires its confirmation header. The bot registers these commands with
Telegram, so typing `/` displays the command menu.
Only the configured Telegram user IDs are accepted.
