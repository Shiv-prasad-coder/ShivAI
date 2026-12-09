"""Tests for 👍/👎 feedback, kept in the database.

Run:  python -m unittest test_feedback -v
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import model.database as database
from model import feedback
from model.database import Database


class FeedbackStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(sqlite_path=":memory:")

    def test_ratings_are_kept_in_the_database(self):
        feedback.save("what is python", "A language.", "dataset", "up", db=self.db)
        feedback.save("who is x", "Not sure.", "ai", "down", "X is a singer.", db=self.db)
        records = feedback.load(self.db)
        self.assertEqual([(r["question"], r["rating"]) for r in records],
                         [("what is python", "up"), ("who is x", "down")])
        self.assertEqual(records[1]["suggestion"], "X is a singer.")
        self.assertNotIn("suggestion", records[0])
        self.assertTrue(records[0]["time"])

    def test_summary_counts_only_the_latest_rating(self):
        feedback.save("q", "a", "dataset", "down", db=self.db)
        feedback.save("q", "a", "dataset", "up", db=self.db)        # changed their mind
        feedback.save("q2", "a2", "ai", "down", "better", db=self.db)
        self.assertEqual(feedback.summary(feedback.load(self.db)),
                         {"total": 2, "up": 1, "down": 1, "suggestions": 1})

    def test_new_knowledge_export(self):
        feedback.save("who is x", "Not sure.", "ai", "down", "X is a singer.", db=self.db)
        feedback.save("taj mahal", "**Taj Mahal** is a [tomb](https://x).", "wikipedia", "up", db=self.db)
        text = feedback.to_conversations(feedback.load(self.db))
        self.assertIn("<|user|>\nwho is x\n<|assistant|>\nX is a singer.\n<|end|>", text)
        self.assertIn("Taj Mahal is a tomb.", text)

    def test_download_is_json_lines(self):
        feedback.save("q", "a", "dataset", "up", db=self.db)
        lines = feedback.to_jsonl(feedback.load(self.db)).splitlines()
        self.assertEqual(json.loads(lines[0])["question"], "q")

    def test_postgres_code_path(self):
        from test_auth import postgres_like_db
        db = postgres_like_db()
        feedback.save("q", "a", "ai", "down", "fix", db=db)
        self.assertEqual(feedback.load(db)[0]["suggestion"], "fix")


class OldFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(feedback, "FEEDBACK_FILE", Path(self.tmp.name) / "feedback.jsonl")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_without_a_database_the_file_is_used(self):
        feedback.save("q", "a", "dataset", "up")
        self.assertEqual(feedback.load()[0]["question"], "q")

    def test_old_file_is_moved_into_the_database_once(self):
        feedback.save("q1", "a1", "dataset", "up")
        feedback.save("q2", "a2", "ai", "down", "fix")
        db = Database(sqlite_path=":memory:")
        self.assertEqual(feedback.import_file(db), 2)
        self.assertEqual([r["question"] for r in feedback.load(db)], ["q1", "q2"])
        self.assertFalse(feedback.FEEDBACK_FILE.exists())
        self.assertEqual(feedback.import_file(db), 0)   # nothing imported twice


class AppFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        os.environ["SHIVAI_OFFLINE"] = "1"
        database._shared = None
        patcher = mock.patch.object(feedback, "FEEDBACK_FILE", Path(self.tmp.name) / "feedback.jsonl")
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        if database._shared is not None:
            database._shared._connection.close()
        database._shared = None
        os.environ.pop("SHIVAI_DB_PATH", None)
        self.tmp.cleanup()

    def test_thumbs_and_suggestion_are_saved_in_the_database(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        at.chat_input[0].set_value("what is python").run()
        at.get("feedback")[0].set_value(0).run()          # 👎
        at.text_input(key="fix-1").set_value("Python is a programming language by Guido.")
        next(b for b in at.button if b.label == "Send").click().run()
        self.assertEqual([e.value for e in at.exception], [])
        records = feedback.load(database.get_database())
        self.assertEqual([r["rating"] for r in records], ["down", "down"])
        self.assertEqual(records[-1]["suggestion"], "Python is a programming language by Guido.")
        self.assertFalse(feedback.FEEDBACK_FILE.exists())   # nothing in a file

    def test_ratings_survive_a_restart(self):
        at = AppTest.from_file("app.py", default_timeout=180).run()
        at.chat_input[0].set_value("hi").run()
        at.get("feedback")[0].set_value(1).run()          # 👍
        database._shared._connection.close()
        database._shared = None                           # "restart": reconnect to the database
        self.assertEqual(feedback.load(database.get_database())[0]["rating"], "up")


if __name__ == "__main__":
    unittest.main(verbosity=1)
