import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from control.watsonbot.bot import COMMANDS, api_request, format_result
from control.watsond.app.manifest import stack_entries


class WatsonBotFormattingTests(unittest.TestCase):
    def test_health_is_human_readable(self):
        message = format_result(
            "/health",
            {"status": "ok", "service": "watsond", "time": "now"},
        )
        self.assertIn("<b>Watson health</b>", message)
        self.assertIn("Checked: now", message)
        self.assertNotIn("{", message)

    def test_services_are_compact(self):
        message = format_result(
            "/services",
            {
                "services": {
                    "memos": [
                        {"state": "running", "health": "healthy"},
                    ],
                    "kavita": [],
                }
            },
        )
        self.assertIn("<b>memos</b>", message)
        self.assertIn("State: running", message)
        self.assertIn("Health: healthy", message)
        self.assertIn("<b>kavita</b>", message)
        self.assertIn("No containers found", message)

    def test_action_is_compact(self):
        message = format_result(
            "/services/memos/restart",
            {"service": "memos", "action": "restart", "state": "running"},
        )
        self.assertIn("Service: memos", message)
        self.assertIn("Action: restart", message)
        self.assertIn("Verified state: <b>running</b>", message)

    def test_disk_is_readable(self):
        message = format_result(
            "/system/disk",
            {
                "filesystems": [
                    {
                        "path": "/",
                        "total_bytes": 500 * 1024**3,
                        "used_bytes": 400 * 1024**3,
                        "free_bytes": 100 * 1024**3,
                        "used_percent": 80.0,
                    }
                ],
                "docker": {
                    "available": True,
                    "images": {"size": "44.55GB", "reclaimable": "11.73GB (26%)"},
                },
            },
        )
        self.assertIn("<b>Watson disk</b>", message)
        self.assertIn("400/500 GB (80.0%)", message)
        self.assertIn("100 GB free", message)
        self.assertIn("44.55GB images", message)
        self.assertIn("11.73GB (26%) reclaimable", message)

    def test_disk_reports_unavailable_docker(self):
        message = format_result(
            "/system/disk",
            {"filesystems": [], "docker": {"available": False, "error": "no docker"}},
        )
        self.assertIn("Docker</b> unavailable: no docker", message)

    def test_menu_matches_registered_handlers(self):
        root = Path(__file__).resolve().parent.parent
        source = (root / "control/watsonbot/bot.py").read_text(encoding="utf-8")
        handlers = set(re.findall(r'CommandHandler\("([a-z]+)"', source))
        menu = {name for name, _ in COMMANDS}
        self.assertEqual(handlers - {"help"}, menu)

    def test_menu_entries_are_valid(self):
        for name, description in COMMANDS:
            self.assertTrue(1 <= len(name) <= 32, name)
            self.assertEqual(name, name.lower())
            self.assertTrue(1 <= len(description) <= 256, name)

    def test_no_hardcoded_service_names(self):
        root = Path(__file__).resolve().parent.parent
        names = stack_entries()
        for relative in ("control/watson/cli.py", "control/watsonbot/bot.py"):
            text = (root / relative).read_text(encoding="utf-8")
            for name in names:
                self.assertNotIn(name, text, f"{relative} hardcodes the stack {name}")

    def test_api_request_requires_telegram_token(self):
        with patch.dict(
            os.environ,
            {"WATSON_TELEGRAM_TOKEN": "", "WATSON_API_TOKEN": "legacy-token"},
        ):
            with self.assertRaises(RuntimeError):
                api_request("/health")


if __name__ == "__main__":
    unittest.main()
