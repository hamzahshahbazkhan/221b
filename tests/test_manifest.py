import tempfile
import unittest
from pathlib import Path

from control.watsond.app import manifest


class ManifestTests(unittest.TestCase):
    def test_manifest_contains_expected_stacks(self):
        stacks = manifest.stack_entries()
        self.assertEqual(
            list(stacks),
            ["nextcloud", "immich", "memos", "kavita", "local_ai", "monitoring"],
        )

    def test_every_stack_points_at_an_existing_compose_file(self):
        for name, path in manifest.stack_paths().items():
            self.assertTrue(path.is_file(), f"{name} is missing {path}")

    def test_rejects_missing_manifest(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.load_manifest(Path("/nonexistent/221b-manifest.yaml"))

    def test_rejects_path_outside_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.yaml"
            target.write_text(
                "version: 1\nstacks:\n  bad:\n    path: ../outside.yml\n",
                encoding="utf-8",
            )
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifest(target)

    def test_rejects_empty_stack_list(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.yaml"
            target.write_text("stacks: {}\n", encoding="utf-8")
            with self.assertRaises(manifest.ManifestError):
                manifest.load_manifest(target)

    def test_validate_rejects_missing_compose_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.yaml"
            target.write_text(
                "stacks:\n  bad:\n    path: core/missing/docker-compose.yml\n",
                encoding="utf-8",
            )
            with self.assertRaises(manifest.ManifestError):
                manifest.validate_manifest(target)

    def test_validate_rejects_invalid_health_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.yaml"
            target.write_text(
                "stacks:\n  bad:\n    path: core/memos/docker-compose.yml\n"
                "    health: not-a-list\n",
                encoding="utf-8",
            )
            with self.assertRaises(manifest.ManifestError):
                manifest.validate_manifest(target)


if __name__ == "__main__":
    unittest.main()
