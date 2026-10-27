import json
import logging
import unittest

from control.watsond.logging_config import JsonFormatter


class JsonLoggingTests(unittest.TestCase):
    def test_record_is_one_json_object(self):
        record = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='%s - "%s %s" %s',
            args=("127.0.0.1", "GET", "/health", 200),
            exc_info=None,
        )
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload["level"], "INFO")
        self.assertEqual(payload["logger"], "uvicorn.access")
        self.assertIn('"GET /health" 200', payload["message"])
        self.assertIn("time", payload)


if __name__ == "__main__":
    unittest.main()
