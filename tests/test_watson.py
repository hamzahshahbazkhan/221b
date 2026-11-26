import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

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
        self.assertEqual(result["version"], "0.2.1")
        self.assertIsInstance(result["uptime_seconds"], int)

    def test_version_reports_manifest_count(self):
        self.assertEqual(
            version(),
            {"service": "watsond", "version": "0.2.1", "manifest_stacks": 6},
        )

    def test_metrics_are_prometheus_compatible(self):
        body = metrics("metrics").body.decode()
        self.assertIn("watsond_up 1", body)
        self.assertIn("watsond_manifest_stacks 6", body)
        self.assertIn('watsond_info{version="0.2.1"} 1', body)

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
                "WATSON_METRICS_TOKEN": "metrics-token",
            },
        ):
            for token, role in (
                ("cli-token", "cli"),
                ("telegram-token", "telegram"),
                ("research-token", "research"),
                ("worker-token", "worker"),
                ("metrics-token", "metrics"),
            ):
                credentials = HTTPAuthorizationCredentials(
                    scheme="Bearer", credentials=token
                )
                self.assertEqual(require_token(credentials), role)

    def test_role_scoping_rejects_other_tokens(self):
        worker_only = require_roles("worker")
        self.assertEqual(worker_only("worker"), "worker")
        with patch("control.watsond.app.main.record"):
            with self.assertRaises(HTTPException) as raised:
                worker_only("research")
        self.assertEqual(raised.exception.status_code, 403)

class WatsonAuthorizationRouteTests(unittest.TestCase):
    TOKENS = {
        "WATSON_CLI_TOKEN": "cli-token",
        "WATSON_TELEGRAM_TOKEN": "telegram-token",
        "WATSON_RESEARCH_TOKEN": "research-token",
        "WATSON_WORKER_TOKEN": "worker-token",
        "WATSON_METRICS_TOKEN": "metrics-token",
    }

    def setUp(self):
        env_patch = patch.dict(os.environ, self.TOKENS)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        record_patch = patch("control.watsond.app.main.record")
        self.record = record_patch.start()
        self.addCleanup(record_patch.stop)
        self.client = TestClient(app)

    @staticmethod
    def headers(role):
        return {"Authorization": f"Bearer {role}-token"}

    def test_only_operators_can_read_services_or_change_them(self):
        with patch("control.watsond.app.main.list_services", return_value={"memos": []}):
            with patch("control.watsond.app.main.change_service", return_value="running") as change:
                for role in ("cli", "telegram"):
                    headers = self.headers(role)
                    self.assertEqual(self.client.get("/services", headers=headers).status_code, 200)
                    self.assertEqual(self.client.post("/services/memos/start", headers=headers).status_code, 200)
                for role in ("research", "worker", "metrics"):
                    headers = self.headers(role)
                    self.assertEqual(self.client.get("/services", headers=headers).status_code, 403, role)
                    self.assertEqual(self.client.post("/services/memos/start", headers=headers).status_code, 403, role)
                self.assertEqual(change.call_count, 2)
                self.record.assert_any_call(
                    actor="research",
                    action="authorization_denied",
                    service=None,
                    success=False,
                    detail="required role: cli, telegram",
                )

    def test_stop_confirmation_is_checked_after_role_authorization(self):
        with patch("control.watsond.app.main.change_service", return_value="stopped") as change:
            response = self.client.post(
                "/services/memos/stop",
                headers={**self.headers("research"), "X-Watson-Confirm": "stop memos"},
            )
            self.assertEqual(response.status_code, 403)
            change.assert_not_called()

            response = self.client.post("/services/memos/stop", headers=self.headers("telegram"))
            self.assertEqual(response.status_code, 409)
            response = self.client.post(
                "/services/memos/stop",
                headers={**self.headers("telegram"), "X-Watson-Confirm": "stop memos"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(change.call_count, 1)

    def test_only_metrics_role_can_scrape_metrics(self):
        self.assertEqual(self.client.get("/metrics", headers=self.headers("metrics")).status_code, 200)
        for role in ("cli", "telegram", "research", "worker"):
            self.assertEqual(self.client.get("/metrics", headers=self.headers(role)).status_code, 403, role)

    def test_only_operator_roles_can_read_disk_and_audit(self):
        with patch("control.watsond.app.main.disk_snapshot", return_value={"filesystems": [], "docker": {}}):
            with patch("control.watsond.app.main.recent", return_value=[]):
                for role in ("cli", "telegram"):
                    headers = self.headers(role)
                    self.assertEqual(self.client.get("/system/disk", headers=headers).status_code, 200)
                    self.assertEqual(self.client.get("/audit", headers=headers).status_code, 200)
                for role in ("research", "worker", "metrics"):
                    headers = self.headers(role)
                    self.assertEqual(self.client.get("/system/disk", headers=headers).status_code, 403, role)
                    self.assertEqual(self.client.get("/audit", headers=headers).status_code, 403, role)

    def test_research_role_cannot_create_a_build_job(self):
        with patch("control.watsond.app.main.job_store.enqueue") as enqueue:
            response = self.client.post(
                "/jobs",
                headers=self.headers("research"),
                json={"role": "build", "kind": "deep", "category": "inbox", "prompt": "test"},
            )
        self.assertEqual(response.status_code, 403)
        enqueue.assert_not_called()

    def test_research_role_can_create_a_research_job(self):
        job = {
            "id": "1234abcd",
            "role": "research",
            "kind": "deep",
            "category": "inbox",
            "prompt": "test",
            "chat_id": 1,
            "status": "queued",
        }
        with patch("control.watsond.app.main.job_store.enqueue", return_value=job) as enqueue:
            response = self.client.post(
                "/jobs",
                headers=self.headers("research"),
                json={"role": "research", "kind": "deep", "category": "inbox", "prompt": "test"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], "1234abcd")
        enqueue.assert_called_once()

    def test_research_job_list_is_filtered_and_worker_cannot_list(self):
        with patch("control.watsond.app.main.job_store.list_jobs", return_value=[]) as listing:
            response = self.client.get("/jobs", headers=self.headers("research"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(listing.call_args.kwargs["role"], "research")
        self.assertEqual(self.client.get("/jobs", headers=self.headers("worker")).status_code, 403)

    def test_research_client_cannot_read_a_build_job(self):
        with patch("control.watsond.app.main.job_store.get", return_value={"id": "abcd", "role": "build"}):
            response = self.client.get("/jobs/abcd", headers=self.headers("research"))
        self.assertEqual(response.status_code, 404)

    def test_worker_cannot_claim_or_update_build_jobs(self):
        with patch("control.watsond.app.main.job_store.claim") as claim:
            response = self.client.post(
                "/jobs/next/claim?role=build", headers=self.headers("worker")
            )
        self.assertEqual(response.status_code, 403)
        claim.assert_not_called()

        with patch("control.watsond.app.main.job_store.get", return_value={"id": "abcd", "role": "build"}):
            with patch("control.watsond.app.main.job_store.set_progress") as update:
                response = self.client.post(
                    "/jobs/abcd/progress",
                    headers=self.headers("worker"),
                    json={"detail": "test"},
                )
        self.assertEqual(response.status_code, 404)
        update.assert_not_called()

    def test_research_role_cannot_acknowledge_a_build_job(self):
        with patch("control.watsond.app.main.job_store.acknowledge", return_value={"id": "abcd", "role": "build"}):
            response = self.client.post("/jobs/abcd/ack", headers=self.headers("research"))
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
