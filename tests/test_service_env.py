import importlib.util
import stat
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "split-service-env.py"
SPEC = importlib.util.spec_from_file_location("split_service_env", SCRIPT)
assert SPEC and SPEC.loader
SERVICE_ENV = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SERVICE_ENV)
render = SERVICE_ENV.render


class SplitServiceEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / ".env"
        self.destination = self.root / "etc" / "221b"
        self.source.write_text(
            "\n".join(
                [
                    "WATSOND_URL=http://127.0.0.1:8765",
                    "WATSON_TIMEOUT_SECONDS=120",
                    "TELEGRAM_BOT_TOKEN=control-bot-secret",
                    "TELEGRAM_RESEARCH_BOT_TOKEN=research-bot-secret",
                    "TELEGRAM_ALERTS_BOT_TOKEN=alerts-bot-secret",
                    "TELEGRAM_ALLOWED_USER_IDS=12345",
                    "WATSON_TELEGRAM_TOKEN=control-api-secret",
                    "WATSON_RESEARCH_TOKEN=research-api-secret",
                    "WATSON_WORKER_TOKEN=worker-api-secret",
                    "DATA_ROOT=/srv/221B-data",
                    "RESEARCH_REPO=/home/dpr/Projects/research",
                    "RESEARCH_MODEL=provider/model",
                    "RESEARCH_TIMEOUT_SECONDS=1200",
                    "RESEARCH_SITE_URL=https://example.invalid",
                    "GRAFANA_URL=http://127.0.0.1:3000",
                    "GRAFANA_API_TOKEN=grafana-read-only-secret",
                    "TAILSCALE_IP=<tailscale-ip>",
                    "IMMICH_DB_PASSWORD=must-not-copy-this",
                ]
            )
            + "\n"
        )
        self.source.chmod(0o600)

    def test_outputs_only_each_service_allowlist_with_private_modes(self):
        paths = render(self.source, self.destination)
        self.assertEqual(
            {path.name for path in paths},
            {"watsonbot.env", "researchbot.env", "alertsbot.env", "research-worker.env"},
        )
        contents = {path.name: path.read_text() for path in paths}
        self.assertIn("TELEGRAM_BOT_TOKEN=control-bot-secret", contents["watsonbot.env"])
        self.assertNotIn("research-bot-secret", contents["watsonbot.env"])
        self.assertIn("WATSON_WORKER_TOKEN=worker-api-secret", contents["research-worker.env"])
        self.assertIn(
            "RESEARCH_REPO=/srv/221B-data/research/repo",
            contents["research-worker.env"],
        )
        self.assertNotIn("TELEGRAM_BOT_TOKEN", contents["research-worker.env"])
        self.assertNotIn("GRAFANA_API_TOKEN", contents["research-worker.env"])
        self.assertNotIn("GRAFANA_ADMIN_PASSWORD", contents["alertsbot.env"])
        self.assertNotIn("TAILSCALE_IP", contents["alertsbot.env"])
        self.assertNotIn("IMMICH_DB_PASSWORD", "\n".join(contents.values()))
        for path in paths:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode), 0o700)

    def test_rejects_duplicate_and_malformed_source_without_evaluation(self):
        self.source.write_text("WATSOND_URL=x\nWATSOND_URL=y\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            render(self.source, self.destination)

        marker = self.root / "not-run"
        self.source.write_text(f"WATSOND_URL=$(touch {marker})\nexport BAD\n")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            render(self.source, self.destination)
        self.assertFalse(marker.exists())

    def test_does_not_follow_a_symlink_as_the_secret_source(self):
        link = self.root / "linked.env"
        link.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "symlink"):
            render(link, self.destination)

    def test_alertsbot_requires_a_service_account_token(self):
        values = self.source.read_text().replace(
            "GRAFANA_API_TOKEN=grafana-read-only-secret",
            "GRAFANA_API_TOKEN=",
        )
        values += "GRAFANA_ADMIN_PASSWORD=legacy-admin-secret\n"
        self.source.write_text(values)
        self.source.chmod(0o600)

        with self.assertRaisesRegex(ValueError, "GRAFANA_API_TOKEN"):
            render(self.source, self.destination)


class ServiceUnitIsolationTests(unittest.TestCase):
    def test_bot_units_use_dynamic_users_and_scoped_environment_files(self):
        units = Path(__file__).resolve().parents[1] / "deploy" / "systemd"
        for name in ("watsonbot", "researchbot", "alertsbot"):
            with self.subTest(unit=name):
                content = (units / f"{name}.service").read_text()
                self.assertIn("DynamicUser=yes", content)
                self.assertIn(f"EnvironmentFile=/etc/221b/{name}.env", content)
                self.assertNotIn("EnvironmentFile=/srv/221B/.env", content)

    def test_worker_unit_has_no_docker_access_and_agent_is_deny_first(self):
        root = Path(__file__).resolve().parents[1]
        unit = (root / "deploy/systemd/research-worker.service").read_text()
        self.assertIn("User=watsonagent", unit)
        self.assertIn("EnvironmentFile=/etc/221b/research-worker.env", unit)
        self.assertIn("ProtectSystem=strict", unit)
        self.assertNotIn("docker", unit.lower())

        policy = (root / "deploy/opencode/agents/research.md").read_text()
        self.assertIn('action: "*"', policy)
        self.assertIn('resource: "content/**"', policy)
        self.assertIn('action: "shell"', policy)
        self.assertIn('action: "external_directory"', policy)
        self.assertIn('resource: "*.env"', policy)


if __name__ == "__main__":
    unittest.main()
