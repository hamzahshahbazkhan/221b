import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from control.watsond.app import audit, services
from control.watsond.app.main import (
    app,
    disk,
    health,
    metrics,
    require_roles,
    require_token,
    service_action,
    version,
)


class WatsonTests(unittest.TestCase):
    def test_health_response(self):
        result = health()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["service"], "watsond")
        self.assertEqual(result["version"], "0.2.0")
        self.assertIsInstance(result["uptime_seconds"], int)

    def test_version_reports_manifest_count(self):
        self.assertEqual(
            version(),
            {"service": "watsond", "version": "0.2.0", "manifest_stacks": 6},
        )

    def test_metrics_are_prometheus_compatible(self):
        body = metrics("cli").body.decode()
        self.assertIn("watsond_up 1", body)
        self.assertIn("watsond_manifest_stacks 6", body)
        self.assertIn('watsond_info{version="0.2.0"} 1', body)

    def test_authentication_accepts_only_configured_token(self):
        with patch.dict(
            os.environ,
            {
                "WATSON_CLI_TOKEN": "test-token",
                "WATSON_TELEGRAM_TOKEN": "",
                "WATSON_API_TOKEN": "",
            },
        ):
            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer", credentials="test-token"
            )
            self.assertEqual(require_token(credentials), "cli")

            with self.assertRaises(HTTPException) as raised:
                require_token(
                    HTTPAuthorizationCredentials(
                        scheme="Bearer", credentials="wrong-token"
                    )
                )
            self.assertEqual(raised.exception.status_code, 401)

    def test_legacy_shared_token_is_rejected(self):
        with patch.dict(
            os.environ,
            {
                "WATSON_CLI_TOKEN": "cli-token",
                "WATSON_TELEGRAM_TOKEN": "telegram-token",
                "WATSON_API_TOKEN": "legacy-token",
            },
        ):
            with self.assertRaises(HTTPException):
                require_token(
                    HTTPAuthorizationCredentials(
                        scheme="Bearer", credentials="legacy-token"
                    )
                )

    def test_openapi_is_not_exposed(self):
        self.assertIsNone(app.docs_url)
        self.assertIsNone(app.redoc_url)
        self.assertIsNone(app.openapi_url)

    def test_status_output_is_sanitized(self):
        output = (
            '[{"Name":"demo","Service":"demo","State":"running",'
            '"Status":"Up","Health":"healthy","Labels":"secret=value",'
            '"Mounts":"/private"}]'
        )
        with patch.object(services, "_run", return_value=output):
            result = services.list_services()
        self.assertEqual(
            result["nextcloud"][0],
            {
                "name": "demo",
                "service": "demo",
                "state": "running",
                "status": "Up",
                "health": "healthy",
            },
        )
        self.assertNotIn("Labels", result["nextcloud"][0])

    def test_start_is_allowlisted_and_does_not_remove_orphans(self):
        calls = []

        def fake_run(name, *args):
            calls.append((name, args))
            if args[:2] == ("ps", "-a"):
                return '[{"Name":"demo","State":"running","Health":"healthy"}]'
            return ""

        with patch.object(services, "_run", side_effect=fake_run):
            self.assertEqual(services.change_service("memos", "start"), "running")

        self.assertIn(("memos", ("up", "-d")), calls)
        self.assertTrue(all("--remove-orphans" not in args for _, args in calls))

        with self.assertRaises(services.UnknownServiceError):
            services.change_service("not-allowlisted", "restart")

    def test_stop_requires_exact_confirmation(self):
        with patch.dict(os.environ, {"WATSON_API_TOKEN": "test-token"}):
            with self.assertRaises(HTTPException) as raised:
                service_action("memos", "stop", actor="api", x_watson_confirm=None)
        self.assertEqual(raised.exception.status_code, 409)

        with patch("control.watsond.app.main.change_service", return_value="stopped"):
            result = service_action(
                "memos",
                "stop",
                actor="api",
                x_watson_confirm="stop memos",
            )
        self.assertEqual(result["state"], "stopped")

    def test_audit_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            database = os.path.join(directory, "audit.db")
            with patch.object(audit, "DB_PATH", audit.Path(database)):
                audit.record(
                    actor="test",
                    action="restart",
                    service="memos",
                    success=True,
                    detail="verified:running",
                )
                events = audit.recent()
        self.assertEqual(events[0]["service"], "memos")
        self.assertEqual(events[0]["detail"], "verified:running")

    def test_disk_route_returns_the_snapshot(self):
        snapshot = {
            "generated_at": "2026-11-22T00:00:00+00:00",
            "filesystems": [],
            "docker": {"available": True},
        }
        with patch("control.watsond.app.main.disk_snapshot", return_value=snapshot):
            self.assertEqual(disk("cli"), snapshot)

    def test_disk_route_is_registered(self):
        self.assertIn("/system/disk", {route.path for route in app.routes})

    def test_job_routes_are_registered(self):
        paths = {route.path for route in app.routes}
        for expected in ("/jobs", "/jobs/{job_id}", "/jobs/{job_id}/claim"):
            self.assertIn(expected, paths)

    def test_new_tokens_map_to_their_roles(self):
        with patch.dict(
            os.environ,
            {
                "WATSON_CLI_TOKEN": "cli-token",
                "WATSON_TELEGRAM_TOKEN": "telegram-token",
                "WATSON_RESEARCH_TOKEN": "research-token",
                "WATSON_WORKER_TOKEN": "worker-token",
            },
        ):
            for token, role in (
                ("cli-token", "cli"),
                ("telegram-token", "telegram"),
                ("research-token", "research"),
                ("worker-token", "worker"),
            ):
                credentials = HTTPAuthorizationCredentials(
                    scheme="Bearer", credentials=token
                )
                self.assertEqual(require_token(credentials), role)

    def test_role_scoping_rejects_other_tokens(self):
        worker_only = require_roles("worker")
        self.assertEqual(worker_only("worker"), "worker")
        with self.assertRaises(HTTPException) as raised:
            worker_only("research")
        self.assertEqual(raised.exception.status_code, 403)

    def test_research_tokens_cannot_control_services(self):
        with patch.dict(
            os.environ,
            {
                "WATSON_CLI_TOKEN": "cli-token",
                "WATSON_TELEGRAM_TOKEN": "telegram-token",
                "WATSON_RESEARCH_TOKEN": "research-token",
                "WATSON_WORKER_TOKEN": "worker-token",
            },
        ):
            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer", credentials="research-token"
            )
            self.assertEqual(require_token(credentials), "research")


if __name__ == "__main__":
    unittest.main()
