"""End-to-end tests of the login / sign-up screens in the real Streamlit app.

Run:  python -m unittest test_auth_ui -v
Each test uses its own temporary SQLite database.
"""

import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import model.database as database

PASSWORD = "Sunrise2026"


class AppAuthTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        database._shared = None  # make the app open the new test database

    def tearDown(self):
        db = database._shared
        if db is not None:
            db._connection.close()
        database._shared = None
        os.environ.pop("SHIVAI_DB_PATH", None)
        self.tmp.cleanup()

    # ----- helpers --------------------------------------------------------

    def new_app(self):
        return AppTest.from_file("app.py", default_timeout=180).run()

    def chat(self, at, text):
        at.chat_input[0].set_value(text).run()
        self.assertEqual([e.value for e in at.exception], [])

    def open_dialog(self, at):
        at.sidebar.button(key="open-auth").click().run()

    def sign_up(self, at, username, password=PASSWORD, confirm=None, email=""):
        self.open_dialog(at)
        at.text_input(key="signup-username").set_value(username)
        at.text_input(key="signup-email").set_value(email)
        at.text_input(key="signup-password").set_value(password)
        at.text_input(key="signup-confirm").set_value(password if confirm is None else confirm)
        self.click(at, "Create account")

    def log_in(self, at, identifier, password=PASSWORD):
        self.open_dialog(at)
        at.text_input(key="login-identifier").set_value(identifier)
        at.text_input(key="login-password").set_value(password)
        self.click(at, "Log in")

    def log_out(self, at):
        at.sidebar.button(key="logout").click().run()

    def click(self, at, label):
        next(b for b in at.button if b.label == label).click().run()
        self.assertEqual([e.value for e in at.exception], [])

    def user(self, at):
        return at.session_state["user"] if "user" in at.session_state else None

    def errors(self, at):
        return [e.value for e in at.error]

    def chat_titles(self, at):
        return [b.label.lstrip("▶ ") for b in at.sidebar.button
                if b.key and b.key.startswith("chat-")]

    def db(self):
        return database.get_database()


class GuestTests(AppAuthTestCase):
    def test_guest_can_chat_without_logging_in(self):
        at = self.new_app()
        self.assertIn("👤 **Guest**", [m.value for m in at.sidebar.markdown])
        self.chat(at, "hi")
        self.assertEqual(len(at.chat_message), 2)
        self.assertIsNone(self.user(at))

    def test_guest_chats_are_not_saved(self):
        at = self.new_app()
        self.chat(at, "hi")
        self.assertEqual(self.db().query("SELECT id FROM conversations"), [])
        self.assertEqual(self.db().query("SELECT id FROM messages"), [])

    def test_login_window_has_both_tabs_and_all_fields(self):
        at = self.new_app()
        self.open_dialog(at)
        self.assertEqual([t.label for t in at.tabs], ["🔐 Log in", "✨ Sign up"])
        keys = {t.key for t in at.text_input}
        self.assertTrue({"login-identifier", "login-password", "signup-username", "signup-email",
                         "signup-password", "signup-confirm"} <= keys)


class SignUpUiTests(AppAuthTestCase):
    def test_sign_up_logs_the_user_in(self):
        at = self.new_app()
        self.sign_up(at, "Shiv_P", email="shiv@example.com")
        self.assertEqual(self.user(at)["username"], "shiv_p")
        self.assertIn("👤 **Shiv_P**", [m.value for m in at.sidebar.markdown])

    def test_guest_chat_is_kept_after_signing_up(self):
        at = self.new_app()
        self.chat(at, "what is python")
        self.sign_up(at, "shiv")
        self.assertEqual(self.chat_titles(at), ["what is python"])
        self.assertEqual(len(self.db().query("SELECT id FROM messages")), 2)

    def test_sign_up_errors_are_shown(self):
        cases = [
            (dict(username="ab"), "3–20"),
            (dict(username="1shiv"), "start with a letter"),
            (dict(username="admin"), "reserved"),
            (dict(username="shiv", password="short1"), "at least 8"),
            (dict(username="shiv", password="password123"), "too common"),
            (dict(username="shiv", password="nodigitshere"), "letter and one number"),
            (dict(username="shiv", confirm="Different99"), "don't match"),
            (dict(username="shiv", email="not-an-email"), "valid email"),
        ]
        for kwargs, message in cases:
            with self.subTest(**kwargs):
                at = self.new_app()
                self.sign_up(at, **kwargs)
                self.assertIsNone(self.user(at))
                self.assertTrue(any(message in e for e in self.errors(at)), self.errors(at))
        self.assertEqual(self.db().query("SELECT id FROM users"), [])

    def test_taken_username_is_rejected(self):
        at = self.new_app()
        self.sign_up(at, "shiv")
        self.log_out(at)
        self.sign_up(at, "SHIV")
        self.assertIsNone(self.user(at))
        self.assertTrue(any("already taken" in e for e in self.errors(at)))


class LoginUiTests(AppAuthTestCase):
    def setUp(self):
        super().setUp()
        at = self.new_app()
        self.sign_up(at, "Shiv_P", email="shiv@example.com")
        self.chat(at, "who is albert einstein")
        self.log_out(at)

    def test_log_out_returns_to_guest_and_clears_the_chat(self):
        at = self.new_app()
        self.log_in(at, "shiv_p")
        self.log_out(at)
        self.assertIsNone(self.user(at))
        self.assertEqual(len(at.chat_message), 0)
        self.assertIn("👤 **Guest**", [m.value for m in at.sidebar.markdown])

    def test_log_in_with_username_or_email_any_case(self):
        for identifier in ["shiv_p", "SHIV_P", "shiv@example.com", "Shiv@Example.com"]:
            with self.subTest(identifier=identifier):
                at = self.new_app()
                self.log_in(at, identifier)
                self.assertEqual(self.user(at)["username"], "shiv_p")

    def test_wrong_password_shows_an_error(self):
        at = self.new_app()
        self.log_in(at, "shiv_p", "Wrong12345")
        self.assertIsNone(self.user(at))
        self.assertIn("Incorrect username/email or password.", self.errors(at))

    def test_unknown_user_shows_the_same_error(self):
        at = self.new_app()
        self.log_in(at, "nobody")
        self.assertIn("Incorrect username/email or password.", self.errors(at))

    def test_empty_login_form_shows_an_error(self):
        at = self.new_app()
        self.log_in(at, "", "")
        self.assertTrue(any("Please enter" in e for e in self.errors(at)))

    def test_lockout_after_five_wrong_passwords(self):
        at = self.new_app()
        for _ in range(5):
            self.log_in(at, "shiv_p", "Wrong12345")
        self.assertTrue(any("locked" in e for e in self.errors(at)))
        self.log_in(at, "shiv_p", PASSWORD)
        self.assertIsNone(self.user(at))
        self.assertTrue(any("Try again in" in e for e in self.errors(at)))

    def test_saved_chats_are_listed_and_can_be_reopened(self):
        at = self.new_app()
        self.log_in(at, "shiv_p")
        self.assertEqual(self.chat_titles(at), ["who is albert einstein"])
        chat_id = self.db().list_conversations(self.user(at)["id"])[0]["id"]
        at.sidebar.button(key=f"chat-{chat_id}").click().run()
        texts = [m.markdown[0].value for m in at.chat_message if m.markdown]
        self.assertEqual(texts[0], "who is albert einstein")
        self.assertEqual(len(at.chat_message), 2)

    def test_continuing_a_reopened_chat_adds_to_it(self):
        at = self.new_app()
        self.log_in(at, "shiv_p")
        chat_id = self.db().list_conversations(self.user(at)["id"])[0]["id"]
        at.sidebar.button(key=f"chat-{chat_id}").click().run()
        self.chat(at, "when was he born")
        self.assertEqual(len(self.db().load_messages(self.user(at)["id"], chat_id)), 4)
        self.assertEqual(len(self.chat_titles(at)), 1)

    def test_new_chat_starts_a_separate_conversation(self):
        at = self.new_app()
        self.log_in(at, "shiv_p")
        at.sidebar.button[[b.label for b in at.sidebar.button].index("✨  New chat")].click().run()
        self.chat(at, "tell me a joke")
        self.assertEqual(self.chat_titles(at), ["tell me a joke", "who is albert einstein"])

    def test_delete_a_chat(self):
        at = self.new_app()
        self.log_in(at, "shiv_p")
        chat_id = self.db().list_conversations(self.user(at)["id"])[0]["id"]
        at.sidebar.button(key=f"delete-chat-{chat_id}").click().run()
        self.assertEqual(self.chat_titles(at), [])
        self.assertEqual(self.db().query("SELECT id FROM messages"), [])

    def test_users_only_see_their_own_chats(self):
        at = self.new_app()
        self.sign_up(at, "other_user")
        self.assertEqual(self.chat_titles(at), [])
        self.chat(at, "what is java")
        self.log_out(at)
        self.log_in(at, "shiv_p")
        self.assertEqual(self.chat_titles(at), ["who is albert einstein"])


class AccountSettingsUiTests(AppAuthTestCase):
    def setUp(self):
        super().setUp()
        self.at = self.new_app()
        self.sign_up(self.at, "shiv")

    def submit(self, label):
        next(b for b in self.at.sidebar.button if b.label == label).click().run()

    def test_change_password(self):
        self.at.sidebar.text_input(key="cp-current").set_value(PASSWORD)
        self.at.sidebar.text_input(key="cp-new").set_value("Moonlight77")
        self.at.sidebar.text_input(key="cp-confirm").set_value("Moonlight77")
        self.submit("Update password")
        self.assertIn("Password updated.", [s.value for s in self.at.sidebar.success])
        self.log_out(self.at)
        self.log_in(self.at, "shiv", PASSWORD)
        self.assertIsNone(self.user(self.at))
        self.log_in(self.at, "shiv", "Moonlight77")
        self.assertEqual(self.user(self.at)["username"], "shiv")

    def test_change_password_with_wrong_current_password(self):
        self.at.sidebar.text_input(key="cp-current").set_value("Wrong12345")
        self.at.sidebar.text_input(key="cp-new").set_value("Moonlight77")
        self.at.sidebar.text_input(key="cp-confirm").set_value("Moonlight77")
        self.submit("Update password")
        self.assertIn("Your current password is incorrect.", [e.value for e in self.at.sidebar.error])

    def test_delete_account_needs_the_confirmation_box(self):
        self.at.sidebar.text_input(key="da-password").set_value(PASSWORD)
        self.submit("Delete my account")
        self.assertIn("Tick the box to confirm.", [e.value for e in self.at.sidebar.error])
        self.assertIsNotNone(self.user(self.at))

    def test_delete_account_needs_the_right_password(self):
        self.at.sidebar.text_input(key="da-password").set_value("Wrong12345")
        self.at.sidebar.checkbox(key="da-sure").check()
        self.submit("Delete my account")
        self.assertIn("Incorrect password.", [e.value for e in self.at.sidebar.error])
        self.assertIsNotNone(self.user(self.at))

    def test_delete_account(self):
        self.chat(self.at, "hi")
        self.at.sidebar.text_input(key="da-password").set_value(PASSWORD)
        self.at.sidebar.checkbox(key="da-sure").check()
        self.submit("Delete my account")
        self.assertIsNone(self.user(self.at))
        self.assertEqual(self.db().query("SELECT id FROM users"), [])
        self.assertEqual(self.db().query("SELECT id FROM conversations"), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
