import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from control.watsond.app import system


def usage(total: int, used: int, free: int) -> SimpleNamespace:
    return SimpleNamespace(total=total, used=used, free=free)


class FilesystemTests(unittest.TestCase):
    def test_filesystems_are_reported(self):
        with patch.dict(os.environ, {"DATA_ROOT": "/srv/221B-data"}):
            with patch.object(system, "_device", side_effect=[1, 2]):
                with patch.object(
                    system.shutil,
                    "disk_usage",
                    side_effect=[
                        usage(500, 400, 100),
                        usage(1000, 250, 750),
                    ],
                ):
                    entries = system._filesystems()

        self.assertEqual([entry["path"] for entry in entries], ["/", "/srv/221B-data"])
        self.assertEqual(entries[0]["used_percent"], 80.0)
        self.assertEqual(entries[1]["used_percent"], 25.0)
        self.assertEqual(entries[1]["free_bytes"], 750)
        self.assertIsInstance(entries[0]["total_bytes"], int)

    def test_same_device_is_not_listed_twice(self):
        with patch.object(system, "_device", return_value=42):
            with patch.object(
                system.shutil, "disk_usage", return_value=usage(100, 50, 50)
            ):
                entries = system._filesystems()

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["path"], "/")

    def test_missing_path_is_reported_per_entry(self):
        with patch.object(system, "_device", side_effect=OSError("missing")):
            entries = system._filesystems()

        self.assertEqual(entries[0]["path"], "/")
        self.assertIn("error", entries[0])


class DockerTests(unittest.TestCase):
    def test_docker_summary_parses_every_group(self):
        rows = [
            {"Type": "Images", "TotalCount": "2", "Active": 1, "Size": "1GB", "Reclaimable": "0B"},
            {"Type": "Containers", "TotalCount": 3, "Active": 3, "Size": "10MB", "Reclaimable": "0B"},
            {"Type": "Local Volumes", "TotalCount": 1, "Active": 1, "Size": "5MB", "Reclaimable": "0B"},
            {"Type": "Build Cache", "TotalCount": 0, "Active": 0, "Size": "0B", "Reclaimable": "0B"},
        ]
        stdout = "\n".join(json.dumps(row) for row in rows)
        completed = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")

        with patch.object(system.subprocess, "run", return_value=completed):
            result = system._docker()

        self.assertTrue(result["available"])
        self.assertEqual(result["images"]["count"], 2)
        self.assertEqual(result["volumes"]["size"], "5MB")
        self.assertIn("build_cache", result)
    def test_docker_failure_is_reported_not_raised(self):
        with patch.object(system.subprocess, "run", side_effect=OSError("no docker")):
            result = system._docker()

        self.assertFalse(result["available"])
        self.assertIn("no docker", result["error"])

    def test_unknown_docker_rows_are_ignored(self):
        stdout = json.dumps({"Type": "Something New", "TotalCount": 1})
        completed = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")

        with patch.object(system.subprocess, "run", return_value=completed):
            result = system._docker()

        self.assertEqual(result, {"available": True})


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        system.reset_cache()

    def tearDown(self):
        system.reset_cache()

    def test_snapshot_is_cached(self):
        with patch.object(system, "_docker", return_value={"available": True}) as docker:
            with patch.object(system, "_filesystems", return_value=[]):
                first = system.disk_snapshot()
                second = system.disk_snapshot()

        self.assertIs(first, second)
        self.assertEqual(docker.call_count, 1)

    def test_force_bypasses_the_cache(self):
        with patch.object(system, "_docker", return_value={"available": True}) as docker:
            with patch.object(system, "_filesystems", return_value=[]):
                system.disk_snapshot()
                system.disk_snapshot(force=True)

        self.assertEqual(docker.call_count, 2)

    def test_snapshot_has_a_timestamp(self):
        with patch.object(system, "_docker", return_value={"available": True}):
            with patch.object(system, "_filesystems", return_value=[]):
                snapshot = system.disk_snapshot()

        self.assertIn("T", snapshot["generated_at"])
        self.assertEqual(snapshot["filesystems"], [])


if __name__ == "__main__":
    unittest.main()
