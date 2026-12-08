"""Tests for the ready-trained AI model (model/llm.py) and when the app uses it.

Run:  python -m unittest test_llm -v
The real model is never loaded: its answers are faked.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import model.database as database
from model import llm


class RequestTypeTests(unittest.TestCase):
    def test_task_requests(self):
        for question in ["write a poem about rain", "Write me an email to my teacher",
                         "can you write a story", "translate good morning to hindi",
                         "give me some ideas for a birthday party", "suggest a name for my dog",
                         "summarize the french revolution", "tell me a joke",
                         "explain recursion like i'm 5", "explain gravity to a child",
                         "make a study plan for exams", "plan a trip to goa", "what should i cook today"]:
            with self.subTest(question=question):
                self.assertTrue(llm.is_task_request(question))

    def test_not_task_requests(self):
        for question in ["what is python", "who is apj abdul kalam", "show me photos of goa",
                         "5 km to miles", "hi", "weather in delhi", "explain recursion",
                         "writer of harry potter", "planets in the solar system"]:
            with self.subTest(question=question):
                self.assertFalse(llm.is_task_request(question))

    def test_continuations(self):
        for question in ["make it shorter", "now in hindi", "shorter please", "another one",
                         "explain it more simply", "translate it to tamil", "add a title",
                         "can you make it funny", "in simple words"]:
            with self.subTest(question=question):
                self.assertTrue(llm.is_continuation(question))
        for question in ["what is java", "who is modi", "hello"]:
            with self.subTest(question=question):
                self.assertFalse(llm.is_continuation(question))


class MessageTests(unittest.TestCase):
    def test_messages_have_instructions_recent_history_and_question(self):
        history = [("user", f"q{i}") for i in range(6)] + [("assistant", "a [link](https://x.y) ![pic](u)")]
        messages = llm.build_messages("make it shorter", history)
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("ShivAI", messages[0]["content"])
        self.assertEqual(len(messages), 1 + llm.HISTORY_MESSAGES + 1)
        self.assertEqual(messages[-2], {"role": "assistant", "content": "a link"})
        self.assertEqual(messages[-1], {"role": "user", "content": "make it shorter"})

    def test_long_history_is_shortened(self):
        messages = llm.build_messages("q", [("assistant", "word " * 500)])
        self.assertLessEqual(len(messages[1]["content"]), llm.HISTORY_CHARS + 2)
        self.assertTrue(messages[1]["content"].endswith("…"))

    def test_empty_and_unknown_roles_are_skipped(self):
        messages = llm.build_messages("q", [("user", ""), ("system", "x"), ("user", "hi")])
        self.assertEqual([m["content"] for m in messages[1:]], ["hi", "q"])


class CleanTests(unittest.TestCase):
    def test_cut_off_answer_ends_at_last_sentence(self):
        text = "First sentence is here. Second sentence is also here. Third one was cut"
        self.assertEqual(llm.clean(text), "First sentence is here. Second sentence is also here.")

    def test_open_code_block_is_closed(self):
        self.assertEqual(llm.clean("Use this:\n```python\nprint(1)"), "Use this:\n```python\nprint(1)\n```")

    def test_empty(self):
        self.assertIsNone(llm.clean("   "))
        self.assertIsNone(llm.clean(None))


class SwitchTests(unittest.TestCase):
    def test_off_in_tests_and_by_setting(self):
        with mock.patch.dict(os.environ, {"SHIVAI_OFFLINE": "1"}):
            self.assertFalse(llm.enabled())
            self.assertIsNone(llm.answer("anything"))
        with mock.patch.dict(os.environ, {"SHIVAI_AI": "off"}):
            os.environ.pop("SHIVAI_OFFLINE", None)
            self.assertFalse(llm.enabled())

    def test_falls_back_when_no_engine_can_load(self):
        with mock.patch.object(llm, "_backend", ("none", "llama.cpp: blocked")), \
                mock.patch.object(llm, "enabled", return_value=True):
            self.assertIsNone(llm.answer("hello"))
            self.assertFalse(llm.available())

    def test_llama_backend_is_called_with_the_messages(self):
        engine = mock.Mock()
        engine.create_chat_completion.return_value = {"choices": [{"message": {"content": "Tokyo."}}]}
        with mock.patch.object(llm, "_backend", ("llama", engine)), \
                mock.patch.object(llm, "enabled", return_value=True):
            self.assertEqual(llm.answer("capital of japan?", [("user", "hi")]), "Tokyo.")
        sent = engine.create_chat_completion.call_args.kwargs["messages"]
        self.assertEqual(sent[-1]["content"], "capital of japan?")
        self.assertEqual(sent[1]["content"], "hi")


class AppRoutingTests(unittest.TestCase):
    """Which questions the app sends to the AI model (with a fake model)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        os.environ["SHIVAI_OFFLINE"] = "1"   # no real web calls
        database._shared = None
        self.asked = []

        def fake_answer(question, history=()):
            self.asked.append((question, list(history)))
            return f"AI answer to: {question}"

        for target, value in [("model.llm.enabled", True)]:
            patcher = mock.patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("model.llm.answer", side_effect=fake_answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.at = AppTest.from_file("app.py", default_timeout=180).run()

    def tearDown(self):
        if database._shared is not None:
            database._shared._connection.close()
        database._shared = None
        os.environ.pop("SHIVAI_DB_PATH", None)
        self.tmp.cleanup()

    def ask(self, question):
        self.at.chat_input[0].set_value(question).run()
        message = self.at.session_state["messages"][-1]
        return message["content"], message.get("source")

    def test_writing_tasks_go_to_the_ai(self):
        self.assertEqual(self.ask("write a short poem about rain"),
                         ("AI answer to: write a short poem about rain", "ai"))

    def test_follow_up_to_an_ai_answer_keeps_the_conversation(self):
        self.ask("write a short poem about rain")
        text, source = self.ask("make it shorter")
        self.assertEqual(source, "ai")
        question, history = self.asked[-1]
        self.assertEqual(question, "make it shorter")
        self.assertIn(("assistant", "AI answer to: write a short poem about rain"), history)

    def test_how_to_questions_go_to_the_ai(self):
        self.assertEqual(self.ask("how to make masala tea")[1], "ai")

    def test_known_answers_still_come_from_the_knowledge_base(self):
        self.assertEqual(self.ask("what is python")[1], "dataset")
        self.assertEqual(self.ask("hi")[1], "dataset")
        self.assertEqual(self.ask("5 km to miles")[1], "skill")
        self.assertEqual(self.asked, [])

    def test_unknown_questions_go_to_the_ai(self):
        self.assertEqual(self.ask("who is the principal of my college")[1], "ai")

    def test_gibberish_does_not_go_to_the_ai(self):
        self.ask("df\\")
        self.assertEqual(self.asked, [])

    def test_ai_turned_off_in_settings(self):
        self.at.sidebar.toggle(key="use_internet").set_value(False).run()
        self.assertNotEqual(self.ask("write a short poem about rain")[1], "ai")
        self.assertEqual(self.asked, [])

    def test_ai_unavailable_falls_back(self):
        with mock.patch("model.llm.answer", return_value=None):
            text, source = self.ask("who is the principal of my college")
        self.assertEqual(source, "unknown")


if __name__ == "__main__":
    unittest.main(verbosity=1)
