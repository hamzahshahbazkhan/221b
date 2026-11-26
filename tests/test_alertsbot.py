import os
import unittest
from pathlib import Path
from unittest.mock import patch

from control.alertsbot.bot import COMMANDS, HANDLERS, _headers, format_alerts


class FormatTests(unittest.TestCase):
    def test_empty_state(self):
        self.assertIn("Nothing firing", format_alerts([]))

    def test_firing_alert_is_readable(self):
        message = format_alerts(
            [
                {
                    "labels": {"alertname": "Endpoint down", "severity": "critical", "service": "memos"},
                    "annotations": {"summary": "memos is not answering"},
                    "startsAt": "2026-11-25T16:00:00Z",
                }
            ]
        )
        self.assertIn("<b>Endpoint down</b>", message)
        self.assertIn("critical", message)
        self.assertIn("memos", message)
        self.assertIn("memos is not answering", message)

    def test_html_is_escaped(self):
        message = format_alerts(
            [{"labels": {"alertname": "<script>x</script>"}, "annotations": {}, "startsAt": ""}]
        )
        self.assertNotIn("<script>", message)

    def test_many_alerts_are_capped(self):
        alerts = [{"labels": {"alertname": f"a{i}"}, "annotations": {}, "startsAt": ""} for i in range(20)]
        message = format_alerts(alerts)
        self.assertIn("and 5 more", message)


class MenuTests(unittest.TestCase):
    def test_menu_matches_handlers(self):
        handlers = {name for name, _ in HANDLERS}
        menu = {name for name, _ in COMMANDS}
        self.assertEqual(handlers - {"help"}, menu)

    def test_menu_entries_are_valid(self):
        for name, description in COMMANDS:
            self.assertTrue(1 <= len(name) <= 32)
            self.assertEqual(name, name.lower())
            self.assertTrue(1 <= len(description) <= 256)


class AuthTests(unittest.TestCase):
    def test_uses_service_account_token(self):
        with patch.dict(os.environ, {"GRAFANA_API_TOKEN": "abc"}):
            self.assertEqual(_headers()["Authorization"], "Bearer abc")

    def test_no_credentials_raises(self):
        with patch.dict(os.environ, {"GRAFANA_API_TOKEN": ""}):
            with self.assertRaises(RuntimeError):
                _headers()

    def test_service_unit_does_not_pass_admin_password_to_bot(self):
        unit = (
            Path(__file__).resolve().parents[1]
            / "deploy/systemd/alertsbot.service"
        ).read_text()
        self.assertIn("UnsetEnvironment=GRAFANA_ADMIN_PASSWORD", unit)


if __name__ == "__main__":
    unittest.main()
