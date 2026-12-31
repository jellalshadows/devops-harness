import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import errors


class TestErrors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["CODEX_HOME"] = self.tmp.name
        os.environ["ENGRAM_BIN"] = "/nonexistent/engram"

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_recall_similar(self):
        errors.record_error("build windows rusty_v8",
                            "path too long en rusty_v8",
                            "CARGO_HOME corto C:\\c", tags=["windows"])
        errors.record_error("chart helm umbrella",
                            "alias sin values", "values por alias")
        hits = errors.recall("compilar windows con rusty_v8")
        self.assertEqual(len(hits), 1)
        self.assertIn("CARGO_HOME", hits[0]["fix"])

    def test_inject_empty_without_history(self):
        self.assertEqual(errors.inject("cualquier tarea"), "")

    def test_inject_short_block(self):
        errors.record_error("release github actions",
                            "Actions no puede crear PRs",
                            "marcar permiso en Settings")
        block = errors.inject("release con github actions")
        self.assertIn("no repetir", block)
        self.assertIn("Settings", block)


if __name__ == "__main__":
    unittest.main()
