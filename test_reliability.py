"""The site keeps working when the network or the database has a problem.

Run:  python -m unittest test_reliability -v
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import model.database as database
from model import feedback
from model.cache import remember
from model.database import Database


class CacheTests(unittest.TestCase):
    def test_answers_are_remembered(self):
        calls = []

        @remember(maxsize=4)
        def look_up(word):
            calls.append(word)
            return f"about {word}"

        self.assertEqual(look_up("cat"), "about cat")
        self.assertEqual(look_up("cat"), "about cat")
        self.assertEqual(calls, ["cat"])

    def test_failures_are_only_remembered_briefly(self):
        results = iter([None, "found it"])

        @remember(maxsize=4, miss_seconds=120)
        def look_up(word):
            return next(results)

        with mock.patch("model.cache.time.monotonic", return_value=1000.0):
            self.assertIsNone(look_up("cat"))
            self.assertIsNone(look_up("cat"))           # no new request straight away
        with mock.patch("model.cache.time.monotonic", return_value=1000.0 + 121):
            self.assertEqual(look_up("cat"), "found it")   # the network is back

    def test_oldest_entries_are_dropped_and_cache_can_be_cleared(self):
        calls = []

        @remember(maxsize=2)
        def look_up(word):
            calls.append(word)
            return word

        for word in ["a", "b", "c", "a"]:
            look_up(word)
        self.assertEqual(calls, ["a", "b", "c", "a"])   # "a" had been dropped
        look_up.cache_clear()
        look_up("c")
        self.assertEqual(calls[-1], "c")


class FailedReadTests(unittest.TestCase):
    def test_a_failed_read_is_rolled_back(self):
        """Postgres refuses every later query until a failed one is rolled back."""
        db = Database(sqlite_path=":memory:")
        connection = mock.Mock()
        connection.cursor.return_value.execute.side_effect = ValueError("bad query")
        db._connection = connection
        with self.assertRaises(ValueError):
            db.query("SELECT nonsense")
        connection.rollback.assert_called_once()


class FeedbackImportTests(unittest.TestCase):
    def test_a_second_old_file_is_imported_without_clashing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        file = Path(tmp.name) / "feedback.jsonl"
        db = Database(sqlite_path=":memory:")
        with mock.patch.object(feedback, "FEEDBACK_FILE", file):
            for answer in ["first", "second"]:
                feedback.save("q", answer, "dataset", "up")      # written to the file
                self.assertEqual(feedback.import_file(db), 1)
                self.assertFalse(file.exists())
            self.assertEqual(sorted(r["answer"] for r in feedback.load(db)), ["first", "second"])
            self.assertEqual(len(list(Path(tmp.name).glob("feedback.imported-*.jsonl"))), 2)


class AppTestCase(unittest.TestCase):
    """Runs the app with a throwaway database and no internet."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, {
            "SHIVAI_DB_PATH": str(Path(self.tmp.name) / "test.db"), "SHIVAI_OFFLINE": "1"})
        env.start()
        self.addCleanup(env.stop)
        database._shared = None

    def tearDown(self):
        if database._shared is not None:
            database._shared._connection.close()
        database._shared = None
        self.tmp.cleanup()


class DatabaseDownTests(AppTestCase):
    """Guests can still chat when database calls fail."""

    def test_questions_are_answered_when_the_database_fails(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        with mock.patch("model.knowledge.find_answer", side_effect=OSError("connection lost")):
            at.chat_input[0].set_value("what is python").run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertIn("Python", at.chat_message[-1].markdown[0].value)


class UnsafeFileNameTests(AppTestCase):
    """A file named like HTML is shown as text, not run as part of the page."""

    def test_file_names_are_escaped(self):
        name = '<img src=x onerror="alert(1)">.pdf'
        at = AppTest.from_file("app.py", default_timeout=180)
        at.session_state["messages"] = [
            {"role": "user", "content": "read this", "attachments": [{"name": name, "kind": "document"}]},
            {"role": "assistant", "content": "Done.", "source": f"file:{name}"},
        ]
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        shown = " ".join(m.value for m in at.markdown)
        self.assertNotIn("<img src=x", shown)
        self.assertGreaterEqual(shown.count("&lt;img src=x"), 2)   # the chip and the badge


if __name__ == "__main__":
    unittest.main(verbosity=1)
