import os
import unittest
from unittest.mock import patch

from control.watsonbot.bot import api_request, format_result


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

    def test_api_request_requires_telegram_token(self):
        with patch.dict(
            os.environ,
            {"WATSON_TELEGRAM_TOKEN": "", "WATSON_API_TOKEN": "legacy-token"},
        ):
            with self.assertRaises(RuntimeError):
                api_request("/health")


if __name__ == "__main__":
    unittest.main()
