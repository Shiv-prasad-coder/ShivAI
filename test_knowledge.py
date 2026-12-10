"""Tests for unanswered-question logging and answers added from the admin panel.

Run:  python -m unittest test_knowledge -v
"""

import os
import tempfile
import unittest
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

import model.database as database
from model import feedback, knowledge
from model.database import Database
from unittest import mock


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(sqlite_path=":memory:")

    def test_normalize_groups_the_same_question(self):
        self.assertEqual(knowledge.normalize_question("  What is   Python?? "), "what is python")
        self.assertEqual(knowledge.normalize_question("what is python"), "what is python")

    def test_log_and_list_most_asked_first(self):
        for question in ["Who is the CEO of Acme?", "who is the ceo of acme", "What is Zorb?"]:
            knowledge.log_question(self.db, question, "unknown")
        top = knowledge.top_unanswered(self.db)
        self.assertEqual([t["normalized"] for t in top], ["who is the ceo of acme", "what is zorb"])
        self.assertEqual(top[0]["count"], 2)
        self.assertEqual(top[0]["question"], "who is the ceo of acme")  # latest wording

    def test_reasons_are_collected(self):
        knowledge.log_question(self.db, "what is zorb", "unknown")
        knowledge.log_question(self.db, "what is zorb", "thumbs_down")
        self.assertEqual(knowledge.top_unanswered(self.db)[0]["reasons"], ["thumbs_down", "unknown"])

    def test_invalid_reason_is_rejected(self):
        with self.assertRaises(ValueError):
            knowledge.log_question(self.db, "what is zorb", "bored")

    def test_empty_and_junk_questions_are_not_logged(self):
        for question in ["", "  ", "?", "!!"]:
            self.assertFalse(knowledge.log_question(self.db, question, "unknown"))
        self.assertEqual(knowledge.top_unanswered(self.db), [])

    def test_long_questions_are_shortened(self):
        knowledge.log_question(self.db, "why " * 200, "unknown")
        self.assertLessEqual(len(knowledge.top_unanswered(self.db)[0]["question"]), 300)

    def test_no_user_information_is_stored(self):
        columns = {row["name"] for row in self.db.query("PRAGMA table_info(question_log)")}
        self.assertEqual(columns, {"id", "question", "normalized", "reason", "created_at", "resolved"})

    def test_adding_an_answer_closes_the_question(self):
        knowledge.log_question(self.db, "What is Zorb?", "unknown")
        knowledge.add_answer(self.db, "What is Zorb?", "Zorb is a made-up word.", "shiv")
        self.assertEqual(knowledge.top_unanswered(self.db), [])
        self.assertEqual(knowledge.list_answers(self.db)[0]["added_by"], "shiv")

    def test_added_answers_are_found(self):
        knowledge.add_answer(self.db, "Who is the CEO of Acme?", "Jane Doe is the CEO of Acme.")
        found = knowledge.find_answer(self.db, "who is the ceo of acme")
        self.assertEqual(found[0], "Jane Doe is the CEO of Acme.")
        self.assertIsNone(knowledge.find_answer(self.db, "what is python"))

    def test_adding_the_same_question_updates_the_answer(self):
        knowledge.add_answer(self.db, "What is Zorb?", "Old answer.")
        knowledge.add_answer(self.db, "what is zorb?", "New answer.")
        self.assertEqual(len(knowledge.list_answers(self.db)), 1)
        self.assertEqual(knowledge.find_answer(self.db, "what is zorb")[0], "New answer.")

    def test_delete_answer(self):
        entry = knowledge.add_answer(self.db, "What is Zorb?", "Zorb is a made-up word.")
        knowledge.delete_answer(self.db, entry)
        self.assertIsNone(knowledge.find_answer(self.db, "what is zorb"))

    def test_dismiss(self):
        knowledge.log_question(self.db, "buy cheap pills", "unknown")
        knowledge.dismiss(self.db, "buy cheap pills")
        self.assertEqual(knowledge.top_unanswered(self.db), [])

    def test_answer_validation(self):
        for question, answer, message in [("", "x", "question"), ("What is Zorb?", "  ", "answer"),
                                          ("q" * 400, "x", "too long"), ("What?", "a" * 5000, "too long")]:
            with self.subTest(message=message), self.assertRaisesRegex(knowledge.KnowledgeError, message):
                knowledge.add_answer(self.db, question, answer)

    def test_index_is_per_database(self):
        other = Database(sqlite_path=":memory:")
        knowledge.add_answer(self.db, "What is Zorb?", "Zorb is a made-up word.")
        self.assertIsNone(knowledge.find_answer(other, "what is zorb"))


class AdminPanelUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # The admin panel imports the old feedback file: use a throwaway one,
        # never the real feedback/feedback.jsonl
        file_patch = mock.patch.object(feedback, "FEEDBACK_FILE",
                                       Path(self.tmp.name) / "feedback.jsonl")
        file_patch.start()
        self.addCleanup(file_patch.stop)
        # Restore the environment afterwards instead of deleting what CI set
        env_patch = mock.patch.dict(os.environ, {
            "SHIVAI_DB_PATH": str(Path(self.tmp.name) / "test.db"),
            "SHIVAI_OFFLINE": "1",   # no Wikipedia: unknown questions stay unknown
        })
        env_patch.start()
        self.addCleanup(env_patch.stop)
        database._shared = None
        # Wrong admin passwords are counted for the whole server: start each test afresh
        st.cache_resource.clear()

    def tearDown(self):
        if database._shared is not None:
            database._shared._connection.close()
        database._shared = None
        self.tmp.cleanup()

    def app(self, admin=True):
        at = AppTest.from_file("app.py", default_timeout=180)
        if admin:
            at.secrets["admin_password"] = "secret-admin"
        return at.run()

    def ask(self, at, text):
        at.chat_input[0].set_value(text).run()
        self.assertEqual([e.value for e in at.exception], [])
        return at.chat_message[-1].markdown[0].value

    def open_admin(self, at):
        at.sidebar.text_input(key="admin-pw").set_value("secret-admin").run()
        at.sidebar.button(key="open-admin").click().run()

    def test_unknown_question_is_logged_and_answer_is_learned(self):
        at = self.app()
        self.assertIn("couldn't find", self.ask(at, "who is the ceo of zorbcorp"))
        self.open_admin(at)
        self.assertTrue(any("who is the ceo of zorbcorp" in m.value for m in at.markdown))
        at.text_area(key="answer-0").set_value("Jane Doe is the CEO of Zorbcorp.")
        next(b for b in at.button if b.label == "✅ Add to knowledge base").click().run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertEqual(self.ask(at, "who is the ceo of zorbcorp?"), "Jane Doe is the CEO of Zorbcorp.")
        self.assertEqual(knowledge.top_unanswered(database.get_database()), [])

    def test_fragments_and_known_questions_are_not_logged(self):
        at = self.app()
        for text in ["df\\", "hi", "what is python", "what is 2+2"]:
            self.ask(at, text)
        self.assertEqual(knowledge.top_unanswered(database.get_database()), [])

    def test_thumbs_down_is_logged(self):
        at = self.app()
        self.ask(at, "what is python")
        at.get("feedback")[0].set_value(0).run()
        top = knowledge.top_unanswered(database.get_database())
        self.assertEqual(top[0]["normalized"], "what is python")
        self.assertEqual(top[0]["reasons"], ["thumbs_down"])

    def test_admin_panel_needs_the_password(self):
        at = self.app()
        at.sidebar.text_input(key="admin-pw").set_value("wrong").run()
        self.assertIn("Wrong password.", [e.value for e in at.sidebar.error])
        self.assertFalse(any(b.key == "open-admin" for b in at.sidebar.button))

    def test_unusual_passwords_do_not_crash(self):
        at = self.app()
        at.sidebar.text_input(key="admin-pw").set_value("pässwört").run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertIn("Wrong password.", [e.value for e in at.sidebar.error])

    def test_wrong_passwords_are_limited(self):
        at = self.app()
        for i in range(5):
            at.sidebar.text_input(key="admin-pw").set_value(f"guess-{i}").run()
        # A wrong password left in the box is not counted again on every click
        at.sidebar.toggle(key="typing").set_value(False).run()
        at.sidebar.toggle(key="typing").set_value(True).run()
        # The 6th guess is refused, even the right password, and in a new tab too
        at.sidebar.text_input(key="admin-pw").set_value("secret-admin").run()
        self.assertFalse(any(b.key == "open-admin" for b in at.sidebar.button))
        self.assertTrue(any("Too many wrong passwords" in e.value for e in at.sidebar.error))
        new_tab = self.app()
        new_tab.sidebar.text_input(key="admin-pw").set_value("secret-admin").run()
        self.assertFalse(any(b.key == "open-admin" for b in new_tab.sidebar.button))

    def test_a_wrong_password_left_in_the_box_counts_once(self):
        at = self.app()
        at.sidebar.text_input(key="admin-pw").set_value("wrong").run()
        for _ in range(6):
            at.sidebar.toggle(key="typing").set_value(_ % 2 == 0).run()
        at.sidebar.text_input(key="admin-pw").set_value("secret-admin").run()
        self.assertTrue(any(b.key == "open-admin" for b in at.sidebar.button))

    def test_number_password_in_secrets(self):
        at = AppTest.from_file("app.py", default_timeout=180)
        at.secrets["admin_password"] = 1234     # admin_password = 1234 in secrets.toml
        at.run()
        at.sidebar.text_input(key="admin-pw").set_value("1234").run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertTrue(any(b.key == "open-admin" for b in at.sidebar.button))

    def test_admin_section_hidden_without_a_password_setting(self):
        at = self.app(admin=False)
        self.assertFalse(any(t.key == "admin-pw" for t in at.sidebar.text_input))


if __name__ == "__main__":
    unittest.main(verbosity=1)
