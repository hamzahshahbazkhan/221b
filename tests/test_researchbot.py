import os
import unittest
from unittest.mock import patch

from control.researchbot.bot import api, format_job, parse_request


class ParseTests(unittest.TestCase):
    def test_plain_question(self):
        self.assertEqual(
            parse_request(["what", "is", "F2L"]), ("inbox", "what is F2L")
        )

    def test_category_flag(self):
        self.assertEqual(
            parse_request(["-c", "hobby/cubing", "how", "to", "look", "ahead"]),
            ("hobby/cubing", "how to look ahead"),
        )

    def test_long_flag(self):
        self.assertEqual(parse_request(["--category", "a/b", "q"]), ("a/b", "q"))

    def test_missing_category_value(self):
        with self.assertRaises(ValueError):
            parse_request(["-c"])

    def test_missing_question(self):
        with self.assertRaises(ValueError):
            parse_request(["-c", "a/b"])


class FormatTests(unittest.TestCase):
    def test_finished_job_shows_the_link(self):
        message = format_job(
            {
                "id": "a1b2c3d4",
                "kind": "deep",
                "category": "hobby/cubing",
                "status": "done",
                "prompt": "lookahead",
                "url": "https://example.test/a.html",
            }
        )
        self.assertIn("<b>Research done</b>", message)
        self.assertIn("a1b2c3d4", message)
        self.assertIn('href="https://example.test/a.html"', message)

    def test_failed_job_shows_the_reason(self):
        message = format_job(
            {
                "id": "deadbeef",
                "kind": "shallow",
                "category": "inbox",
                "status": "failed",
                "prompt": "q",
                "detail": "citations without a source: 3",
            }
        )
        self.assertIn("failed", message)
        self.assertIn("citations without a source", message)

    def test_prompt_is_escaped(self):
        message = format_job(
            {
                "id": "x",
                "kind": "shallow",
                "category": "inbox",
                "status": "queued",
                "prompt": "<script>alert(1)</script>",
            }
        )
        self.assertNotIn("<script>", message)


class AuthTests(unittest.TestCase):
    def test_api_requires_a_research_token(self):
        with patch.dict(os.environ, {"WATSON_RESEARCH_TOKEN": ""}):
            with self.assertRaises(RuntimeError):
                api("/jobs")


if __name__ == "__main__":
    unittest.main()
