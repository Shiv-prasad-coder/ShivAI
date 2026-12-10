"""Tests for the ready-trained AI model (model/llm.py) and when the app uses it.

Run:  python -m unittest test_llm -v
The real model is never loaded: its answers are faked.
"""

import json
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


REAL_ENABLED, REAL_FREE_MEMORY, REAL_LOAD = llm.enabled, llm.free_memory_mb, llm._load


class FakeStore:
    """Stands in for the database's get_state/set_state."""

    def __init__(self):
        self.values = {}

    def get_state(self, name, default=None):
        return json.loads(self.values[name]) if name in self.values else default

    def set_state(self, name, value):
        self.values[name] = json.dumps(value)


def streaming(*pieces):
    """A fake llama.cpp engine that streams these pieces of text."""
    engine = mock.Mock()
    engine.create_chat_completion.side_effect = lambda **kwargs: iter(
        [{"choices": [{"delta": {"content": piece}}]} for piece in pieces])
    return engine


class GuardedTestCase(unittest.TestCase):
    """Each test gets a clean AI module: no model, fresh health record, AI on."""

    def setUp(self):
        self.store = FakeStore()
        for name, value in [("_backend", None), ("_store", self.store), ("_loader", None),
                            ("_crash_checked", False), ("_errors_in_row", 0),
                            ("_failed_at", 0.0), ("_busy_here", False)]:
            patcher = mock.patch.object(llm, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # _load: never load (or download) the real model in tests
        for target, kwargs in [("enabled", {"return_value": True}),
                               ("free_memory_mb", {"return_value": None}),
                               ("_load", {"return_value": None})]:
            patcher = mock.patch.object(llm, target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def health(self):
        return self.store.get_state(llm.HEALTH, {})

    def use_engine(self, engine):
        llm._backend = ("llama", engine)


class SwitchTests(GuardedTestCase):
    def test_off_in_tests_and_by_setting(self):
        with mock.patch.object(llm, "enabled", REAL_ENABLED):
            with mock.patch.dict(os.environ, {"SHIVAI_OFFLINE": "1"}):
                self.assertFalse(llm.enabled())
                self.assertIsNone(llm.answer("anything"))
                self.assertIn("Turned off", llm.status())
            with mock.patch.dict(os.environ, {"SHIVAI_AI": "off"}):
                offline = os.environ.pop("SHIVAI_OFFLINE", None)
                try:
                    self.assertFalse(llm.enabled())
                finally:
                    if offline:
                        os.environ["SHIVAI_OFFLINE"] = offline

    def test_falls_back_when_no_engine_can_load(self):
        llm._backend = ("none", "llama.cpp: blocked")
        self.assertIsNone(llm.answer("hello"))
        self.assertIn("can't run here", llm.status())

    def test_llama_backend_is_called_with_the_messages(self):
        engine = streaming("Tok", "yo.")
        self.use_engine(engine)
        self.assertEqual(llm.answer("capital of japan?", [("user", "hi")]), "Tokyo.")
        sent = engine.create_chat_completion.call_args.kwargs["messages"]
        self.assertEqual(sent[-1]["content"], "capital of japan?")
        self.assertEqual(sent[1]["content"], "hi")
        self.assertIn("Ready", llm.status())


class CrashProtectionTests(GuardedTestCase):
    def crash_while(self, what, now):
        """The site stopped while the AI was busy, then started again."""
        self.store.set_state(llm.HEALTH, {**self.health(), "busy_since": now - 5, "busy_with": what})
        llm._crash_checked = False
        with mock.patch.object(llm.time, "time", return_value=now):
            llm.start(self.store)

    def test_a_crash_rests_the_ai_for_an_hour(self):
        now = 1_000_000
        self.crash_while("answering", now)
        health = self.health()
        self.assertEqual(health["off_until"], now + 3600)
        self.assertIsNone(health["busy_since"])
        self.assertIn("answering", health["reason"])
        ok, why = llm.usable(now=now + 10)
        self.assertFalse(ok)
        self.assertIn("resting until", why)
        self.assertTrue(llm.usable(now=now + 3601)[0])

    def test_repeated_crashes_rest_longer(self):
        now = 1_000_000
        for hours in (1, 6, 24):
            self.crash_while("loading", now)
            self.assertEqual(self.health()["off_until"], now + hours * 3600)
            now += hours * 3600 + 60   # crashes again soon after waking up

    def test_old_crashes_are_forgotten(self):
        self.crash_while("answering", 1_000_000)
        self.crash_while("answering", 1_000_000 + 2 * 24 * 3600)
        self.assertEqual(self.health()["crashes"], 1)

    def test_no_crash_no_rest(self):
        llm.start(self.store)
        self.assertNotIn("off_until", self.health())

    def test_no_answer_while_resting_and_wake_up(self):
        engine = streaming("Hi.")
        self.use_engine(engine)
        self.crash_while("answering", llm.time.time())
        self.assertIsNone(llm.answer("hello"))
        engine.create_chat_completion.assert_not_called()
        self.assertIn("resting", llm.status())
        llm.wake_up()
        self.assertEqual(llm.answer("hello"), "Hi.")

    def test_busy_while_answering_and_cleared_after(self):
        seen = []

        def generate(**kwargs):
            seen.append(self.health().get("busy_with"))
            return iter([{"choices": [{"delta": {"content": "Done."}}]}])

        engine = mock.Mock()
        engine.create_chat_completion.side_effect = generate
        self.use_engine(engine)
        llm.answer("hello")
        self.assertEqual(seen, ["answering"])   # a crash here would be noticed next start
        self.assertIsNone(self.health()["busy_since"])


class ResourceTests(GuardedTestCase):
    def test_not_enough_memory_to_load(self):
        with mock.patch.object(llm, "free_memory_mb", return_value=300):
            ok, why = llm.usable()
            self.assertFalse(ok)
            self.assertIn("not enough free memory", why)
            llm.start(self.store)
            self.assertIsNone(llm._loader)   # didn't even try to load

    def test_not_enough_memory_to_answer(self):
        engine = streaming("Hi.")
        self.use_engine(engine)
        with mock.patch.object(llm, "free_memory_mb", return_value=150):
            self.assertIsNone(llm.answer("hello"))
        engine.create_chat_completion.assert_not_called()
        with mock.patch.object(llm, "free_memory_mb", return_value=500):
            self.assertEqual(llm.answer("hello"), "Hi.")

    def test_long_answers_are_stopped(self):
        self.use_engine(streaming("One. ", "Two. ", "Three. ", "Four."))
        clock = iter(range(0, 1000, 30))   # each piece "takes" 30 seconds
        with mock.patch.object(llm.time, "monotonic", side_effect=lambda: next(clock)):
            self.assertEqual(llm.answer("count"), "One. Two.")

    def test_nobody_waits_long_behind_another_answer(self):
        self.use_engine(streaming("Hi."))
        with mock.patch.object(llm, "QUEUE_SECONDS", 0.05):
            llm._run_lock.acquire()
            try:
                self.assertIsNone(llm.answer("hello"))
            finally:
                llm._run_lock.release()
            self.assertEqual(llm.answer("hello"), "Hi.")

    def test_repeated_errors_rest_the_ai(self):
        engine = mock.Mock()
        engine.create_chat_completion.side_effect = RuntimeError("boom")
        self.use_engine(engine)
        for _ in range(llm.MAX_ERRORS):
            self.assertIsNone(llm.answer("hello"))
        self.assertIn("errors in a row", self.health()["reason"])
        self.assertFalse(llm.usable()[0])

    def test_one_error_does_not_rest_the_ai(self):
        engine = mock.Mock()
        engine.create_chat_completion.side_effect = [RuntimeError("boom"),
                                                     iter([{"choices": [{"delta": {"content": "Ok."}}]}])]
        self.use_engine(engine)
        self.assertIsNone(llm.answer("hello"))
        self.assertEqual(llm.answer("hello"), "Ok.")

    def test_model_still_loading_does_not_block(self):
        with mock.patch.object(llm, "LOAD_WAIT_SECONDS", 0.05), \
                mock.patch.object(llm, "_load", REAL_LOAD), \
                mock.patch.object(llm, "_open_engine", side_effect=lambda: llm.time.sleep(1) or ("none", "x")):
            started = llm.time.monotonic()
            self.assertIsNone(llm.answer("hello"))
            self.assertLess(llm.time.monotonic() - started, 0.9)
            llm._loader.join()

    def test_memory_reading(self):
        free = REAL_FREE_MEMORY()   # None on Windows; a number on Linux (GitHub Actions)
        self.assertTrue(free is None or free > 0)


class StreamingTests(GuardedTestCase):
    def test_text_is_shown_while_it_is_written(self):
        self.use_engine(streaming("Rain ", "falls ", "softly."))
        shown = []
        with mock.patch.object(llm, "STREAM_EVERY", 0):
            text = llm.answer("poem", on_text=shown.append)
        self.assertEqual(text, "Rain falls softly.")
        self.assertEqual(shown, ["Rain ", "Rain falls ", "Rain falls softly."])

    def test_updates_are_not_sent_too_often(self):
        self.use_engine(streaming(*[f"w{i} " for i in range(50)]))
        shown = []
        llm.answer("long", on_text=shown.append)   # all pieces arrive at once
        self.assertEqual(len(shown), 1)

    def test_visitor_leaving_mid_answer_frees_the_model(self):
        """A new message from the visitor stops Streamlit's script (a BaseException)."""

        class ScriptStopped(BaseException):
            pass

        def stop_script(text):
            raise ScriptStopped()

        self.use_engine(streaming("One ", "two ", "three."))
        with mock.patch.object(llm, "STREAM_EVERY", 0), self.assertRaises(ScriptStopped):
            llm.answer("count", on_text=stop_script)
        self.assertFalse(llm._run_lock.locked())          # the next answer can run
        self.assertIsNone(self.health()["busy_since"])   # not mistaken for a crash
        self.assertEqual(llm._errors_in_row, 0)          # not counted as an error
        self.assertEqual(llm.answer("again"), "One two three.")


class DatabaseStateTests(unittest.TestCase):
    def test_health_is_kept_in_the_database(self):
        from model.database import Database
        db = Database(sqlite_path=":memory:")
        self.assertEqual(db.get_state("ai_health", {}), {})
        db.set_state("ai_health", {"off_until": 5})
        db.set_state("ai_health", {"off_until": 6, "reason": "x"})
        self.assertEqual(db.get_state("ai_health"), {"off_until": 6, "reason": "x"})


class AppRoutingTests(unittest.TestCase):
    """Which questions the app sends to the AI model (with a fake model)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        os.environ["SHIVAI_OFFLINE"] = "1"   # no real web calls
        database._shared = None
        self.asked = []

        def fake_answer(question, history=(), on_text=None):
            self.asked.append((question, list(history)))
            if on_text:   # the answer appears word by word while it's written
                on_text("AI answer")
            return f"AI answer to: {question}"

        for target, value in [("model.llm.enabled", True), ("model.llm.start", None)]:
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
        # Shown in full once written (the word-by-word version is replaced)
        self.assertIn("AI answer to: write a short poem about rain",
                      [m.value for m in self.at.markdown])
        self.assertNotIn("AI answer ▌", [m.value for m in self.at.markdown])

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


class ReliabilityTests(GuardedTestCase):
    def test_too_long_questions_skip_the_ai_without_counting_as_errors(self):
        engine = streaming("never")
        self.use_engine(engine)
        for _ in range(llm.MAX_ERRORS + 1):
            self.assertIsNone(llm.answer("write " + "x" * llm.MAX_QUESTION_CHARS))
        engine.create_chat_completion.assert_not_called()
        self.assertEqual(llm.usable()[0], True)   # not resting

    def test_context_window_errors_are_not_counted(self):
        engine = mock.Mock()
        engine.create_chat_completion.side_effect = ValueError(
            "Requested tokens (2100) exceed context window of 2048")
        self.use_engine(engine)
        for _ in range(llm.MAX_ERRORS + 1):
            self.assertIsNone(llm.answer("q"))
        self.assertEqual(llm.usable()[0], True)

    def test_failed_load_is_tried_again_later(self):
        llm._backend, llm._failed_at = ("none", "llama.cpp: OSError"), 1000.0
        with mock.patch.object(llm.time, "time", return_value=1000.0 + 60):
            llm.start()
        self.assertEqual(llm._backend[0], "none")          # too soon
        with mock.patch.object(llm.time, "time", return_value=1000.0 + llm.RETRY_LOAD_SECONDS + 1):
            llm.start()
        self.assertIsNone(llm._backend)                     # loading is tried again

    def test_wake_up_retries_a_failed_load(self):
        llm._backend = ("none", "download failed")
        llm.wake_up()
        self.assertIsNone(llm._backend)

    def test_normal_shutdown_is_not_a_crash(self):
        llm._set_busy("loading")
        llm._clear_busy_on_exit()       # what atexit runs when the site stops normally
        llm._crash_checked = False
        llm.start()
        self.assertNotIn("off_until", self.health())
        self.assertTrue(llm.usable()[0])

    def test_real_crash_still_rests_the_ai(self):
        llm._set_busy("answering")      # the process dies here: no exit handler runs
        llm._crash_checked = False
        llm.start()
        self.assertFalse(llm.usable()[0])


if __name__ == "__main__":
    unittest.main(verbosity=1)
