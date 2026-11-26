import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from control.watsond.app import jobs


class JobStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = patch.object(jobs, "DB_PATH", Path(self.directory.name) / "jobs.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def enqueue(self, **overrides):
        values = {
            "role": "research",
            "kind": "deep",
            "category": "inbox",
            "prompt": "how do I look ahead during F2L",
        }
        values.update(overrides)
        return jobs.enqueue(**values)

    def test_enqueue_returns_a_queued_job(self):
        job = self.enqueue()
        self.assertEqual(job["status"], "queued")
        self.assertEqual(len(job["id"]), 8)
        self.assertEqual(job["kind"], "deep")
        self.assertEqual(job["attempts"], 0)
        self.assertEqual(job["notified"], 0)
        self.assertIsNone(job["started_at"])

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.enqueue(kind="gigantic")

    def test_bad_category_is_rejected(self):
        for category in ("../etc", "Hobby", "a//b", "", "a b"):
            with self.subTest(category=category):
                with self.assertRaises(ValueError):
                    self.enqueue(category=category)

    def test_empty_prompt_is_rejected(self):
        with self.assertRaises(ValueError):
            self.enqueue(prompt="   ")

    def test_claim_takes_the_oldest_job(self):
        first = self.enqueue(prompt="first")
        self.enqueue(prompt="second")
        claimed = jobs.claim()
        self.assertEqual(claimed["id"], first["id"])
        self.assertEqual(claimed["status"], "running")
        self.assertEqual(claimed["attempts"], 1)
        self.assertIsNotNone(claimed["started_at"])

    def test_claim_returns_none_when_the_queue_is_empty(self):
        self.assertIsNone(jobs.claim())

    def test_claim_filters_by_role(self):
        self.enqueue(role="build", prompt="build something")
        research = self.enqueue(role="research")
        self.assertEqual(jobs.claim(role="research")["id"], research["id"])
        self.assertIsNone(jobs.claim(role="research"))

    def test_finish_records_result(self):
        job = self.enqueue()
        jobs.claim()
        finished = jobs.finish(job["id"], "done", detail="published", url="https://example.test/a")
        self.assertEqual(finished["status"], "done")
        self.assertEqual(finished["url"], "https://example.test/a")
        self.assertIsNotNone(finished["finished_at"])

    def test_finish_rejects_a_non_final_status(self):
        job = self.enqueue()
        with self.assertRaises(ValueError):
            jobs.finish(job["id"], "running")

    def test_finish_does_nothing_when_the_job_is_queued(self):
        job = self.enqueue()
        unchanged = jobs.finish(job["id"], "done")
        self.assertEqual(unchanged["status"], "queued")

    def test_acknowledge_marks_a_finished_job(self):
        job = self.enqueue()
        jobs.claim()
        jobs.finish(job["id"], "failed", detail="no sources")
        self.assertEqual(jobs.acknowledge(job["id"])["notified"], 1)

    def test_progress_only_applies_to_a_running_job(self):
        job = self.enqueue()
        self.assertEqual(jobs.set_progress(job["id"], "ignored")["detail"], "")
        jobs.claim()
        self.assertEqual(jobs.set_progress(job["id"], "reading 2/6")["detail"], "reading 2/6")

    def test_list_is_newest_first_and_filterable(self):
        old = self.enqueue(prompt="old")
        new = self.enqueue(prompt="new")
        jobs.claim()
        running = jobs.list_jobs(status="running")
        self.assertEqual([job["id"] for job in running], [old["id"]])
        everything = jobs.list_jobs(limit=10)
        self.assertEqual({job["id"] for job in everything}, {old["id"], new["id"]})

    def test_list_can_filter_by_role(self):
        research = self.enqueue(role="research", prompt="research")
        build = self.enqueue(role="build", prompt="build")
        listed = jobs.list_jobs(role="research")
        self.assertEqual([job["id"] for job in listed], [research["id"]])
        self.assertNotIn(build["id"], {job["id"] for job in listed})

    def test_requeue_stale_returns_abandoned_jobs(self):
        job = self.enqueue()
        jobs.claim()
        with jobs._connect() as connection:
            connection.execute(
                "UPDATE jobs SET started_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
                (job["id"],),
            )
        self.assertEqual(jobs.requeue_stale(), 1)
        self.assertEqual(jobs.get(job["id"])["status"], "queued")

    def test_requeue_stale_leaves_fresh_jobs_alone(self):
        self.enqueue()
        jobs.claim()
        self.assertEqual(jobs.requeue_stale(), 0)

    def test_requeue_stale_can_be_limited_to_one_role(self):
        research = self.enqueue(role="research", prompt="research")
        build = self.enqueue(role="build", prompt="build")
        jobs.claim(role="research")
        jobs.claim(role="build")
        with jobs._connect() as connection:
            connection.execute(
                "UPDATE jobs SET started_at = '2020-01-01T00:00:00+00:00' "
                "WHERE id IN (?, ?)",
                (research["id"], build["id"]),
            )
        self.assertEqual(jobs.requeue_stale(role="research"), 1)
        self.assertEqual(jobs.get(research["id"])["status"], "queued")
        self.assertEqual(jobs.get(build["id"])["status"], "running")

    def test_requeue_stale_can_be_limited_to_one_role(self):
        research = self.enqueue(role="research", prompt="research work")
        build = self.enqueue(role="build", prompt="build work")
        jobs.claim(role="research")
        jobs.claim(role="build")
        with jobs._connect() as connection:
            connection.execute(
                "UPDATE jobs SET started_at = '2020-01-01T00:00:00+00:00' "
                "WHERE id IN (?, ?)",
                (research["id"], build["id"]),
            )

        self.assertEqual(jobs.requeue_stale(role="research"), 1)
        self.assertEqual(jobs.get(research["id"])["status"], "queued")
        self.assertEqual(jobs.get(build["id"])["status"], "running")


if __name__ == "__main__":
    unittest.main()
