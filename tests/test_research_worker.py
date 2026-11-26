import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from control.research import worker


def git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return completed.stdout.strip()


class ResearchWorkerGitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "site"
        self.remote = self.root / "site.git"
        self.worktrees = self.root / "worktrees"
        self.data = self.root / "data"
        self.base.mkdir()
        git(self.base, "init", "-b", "main")
        git(self.base, "config", "user.name", "Research Test")
        git(self.base, "config", "user.email", "research-test@example.invalid")
        (self.base / "AGENTS.md").write_text("test contract\n")
        (self.base / "README.md").write_text("site\n")
        (self.base / "assets").mkdir()
        (self.base / "assets" / "style.css").write_text("body {}\n")
        (self.base / "templates").mkdir()
        (self.base / "templates" / "base.html").write_text(
            "<!doctype html><title>{{title}}</title><main>{{content}}</main>"
        )
        (self.base / "templates" / "index.html").write_text(
            "<h1>{{title}}</h1>{{categories}}{{items}}"
        )
        git(self.base, "add", ".")
        git(self.base, "commit", "-m", "initial")
        subprocess.run(
            ["git", "init", "--bare", str(self.remote)],
            check=True,
            capture_output=True,
        )
        git(self.base, "remote", "add", "origin", str(self.remote))
        git(self.base, "push", "-u", "origin", "main")
        for name, value in (
            ("BASE_REPO", self.base),
            ("REPO", self.base),
            ("WORKTREE_ROOT", self.worktrees),
            ("DATA_ROOT", self.data),
            ("SITE_URL", "https://example.invalid"),
        ):
            patcher = patch.object(worker, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_prepare_creates_an_isolated_worktree(self):
        self.assertEqual(worker.prepare("a1b2c3d4"), [])
        worktree = self.worktrees / "a1b2c3d4"
        self.assertEqual(worker.REPO, worktree)
        (worktree / "content").mkdir()
        (worktree / "content" / "human-edit.txt").write_text("isolated draft\n")
        self.assertFalse((self.base / "content" / "human-edit.txt").exists())

        worker.remove_job_worktree("a1b2c3d4", preserve_draft=True)

        self.assertFalse(worktree.exists())
        self.assertEqual(worker.REPO, self.base)
        archived = self.data / "research/a1b2c3d4/content/human-edit.txt"
        self.assertEqual(archived.read_text(), "isolated draft\n")
        self.assertTrue(worker.workspace_is_clean(self.base))

    def test_prepare_refuses_a_dirty_base_checkout(self):
        (self.base / "uncommitted.txt").write_text("keep me\n")
        problems = worker.prepare("a1b2c3d4")
        self.assertIn("uncommitted changes", problems[0])
        self.assertTrue((self.base / "uncommitted.txt").exists())
        self.assertFalse((self.worktrees / "a1b2c3d4").exists())

    def test_invalid_job_id_cannot_choose_a_worktree_path(self):
        problems = worker.prepare("../../outside")
        self.assertEqual(problems, ["invalid job id"])
        self.assertFalse((self.worktrees.parent / "outside").exists())

    def test_collect_article_rejects_symlinked_output(self):
        self.assertEqual(worker.prepare("a1b2c3d4"), [])
        content = self.worktrees / "a1b2c3d4" / "content" / "inbox"
        content.mkdir(parents=True)
        external = self.root / "outside.html"
        external.write_text("external content\n")
        (content / "note.html").symlink_to(external)

        article, problems = worker.collect_article("inbox")

        self.assertIsNone(article)
        self.assertIn("symlink", problems[0])
        worker.remove_job_worktree("a1b2c3d4", preserve_draft=True)
        self.assertTrue(external.exists())

    def test_publish_stages_only_job_article_and_generated_indexes(self):
        self.assertEqual(worker.prepare("a1b2c3d4"), [])
        content = self.worktrees / "a1b2c3d4" / "content" / "inbox"
        content.mkdir(parents=True)
        article = content / "note.html"
        article.write_text("<h1>Test note</h1>\n")
        article.with_suffix(".json").write_text(
            json.dumps(
                {
                    "title": "Test note",
                    "summary": "A test note.",
                    "category": "inbox",
                    "slug": "note",
                    "date": "2026-11-26",
                    "words": 1,
                    "sources": [{"title": "Source", "url": "https://example.invalid/source"}],
                }
            )
        )
        (self.worktrees / "a1b2c3d4" / "human-edit.txt").write_text(
            "must not publish\n"
        )
        job = {"id": "a1b2c3d4", "category": "inbox"}

        ok, detail, url = worker.publish(article, job)

        self.assertTrue(ok, detail)
        self.assertIn("pushed", detail)
        self.assertEqual(url, "https://example.invalid/content/inbox/note.html")
        remote_files = git(
            self.base,
            "--git-dir",
            str(self.remote),
            "ls-tree",
            "-r",
            "--name-only",
            "main",
        )
        self.assertIn("content/inbox/note.html", remote_files)
        self.assertNotIn("human-edit.txt", remote_files)

    def test_worker_lock_prevents_a_second_instance(self):
        lock = self.data / "research" / "worker.lock"
        first = worker.acquire_worker_lock(lock)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(worker.acquire_worker_lock(lock))
        finally:
            first.close()
        second = worker.acquire_worker_lock(lock)
        self.assertIsNotNone(second)
        second.close()

    def test_agent_environment_excludes_service_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "HOME": "/home/dpr",
                "PATH": "/usr/bin",
                "WATSON_WORKER_TOKEN": "must-not-reach-agent",
                "GIT_SSH_COMMAND": "must-not-reach-agent",
                "TELEGRAM_BOT_TOKEN": "must-not-reach-agent",
                "TAVILY_API_KEY": "search-provider-key",
            },
            clear=True,
        ):
            env = worker.agent_environment(self.worktrees / "job")
        self.assertEqual(env["HOME"], "/home/dpr")
        self.assertEqual(env["PWD"], str(self.worktrees / "job"))
        self.assertNotIn("WATSON_WORKER_TOKEN", env)
        self.assertNotIn("GIT_SSH_COMMAND", env)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", env)
        self.assertEqual(env["TAVILY_API_KEY"], "search-provider-key")


if __name__ == "__main__":
    unittest.main()
