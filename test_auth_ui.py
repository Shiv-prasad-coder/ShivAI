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
import model.mailer as mailer

PASSWORD = "Sunrise2026"


class AppAuthTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        os.environ["EMAIL_DEV_MODE"] = "true"  # codes are kept, not emailed
        database._shared = None  # make the app open the new test database
        mailer._shared = None

    def tearDown(self):
        db = database._shared
        if db is not None:
            db._connection.close()
        database._shared = None
        mailer._shared = None
        os.environ.pop("SHIVAI_DB_PATH", None)
        os.environ.pop("EMAIL_DEV_MODE", None)
        self.tmp.cleanup()

    # ----- helpers --------------------------------------------------------

    def new_app(self):
        return AppTest.from_file("app.py", default_timeout=180).run()

    def chat(self, at, text):
        at.chat_input[0].set_value(text).run()
        self.assertEqual([e.value for e in at.exception], [])

    def open_dialog(self, at):
        at.sidebar.button(key="open-auth").click().run()

    def sign_up(self, at, username, password=PASSWORD, confirm=None, email=None, verify=True):
        """Fill in the sign-up form; then (if verify) enter the emailed code."""
        if email is None:
            email = f"{''.join(c for c in username.lower() if c.isalnum()) or 'user'}@example.com"
        self.open_dialog(at)
        at.text_input(key="signup-username").set_value(username)
        at.text_input(key="signup-email").set_value(email)
        at.text_input(key="signup-password").set_value(password)
        at.text_input(key="signup-confirm").set_value(password if confirm is None else confirm)
        self.click(at, "Create account")
        if verify and self.on_step(at, "verify-code"):
            self.enter_code(at, self.last_code())

    def outbox(self):
        return mailer.get_mailer().outbox

    def last_code(self):
        import re
        return re.search(r"\b(\d{6})\b", self.outbox()[-1]["text"]).group(1)

    def on_step(self, at, field_key):
        return any(t.key == field_key for t in at.text_input)

    def enter_code(self, at, code):
        at.text_input(key="verify-code").set_value(code)
        self.click(at, "Verify email")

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
        self.assertEqual([t.label for t in at.tabs], ["🔐 Log in", "✨ Sign up", "🔑 Forgot password"])
        keys = {t.key for t in at.text_input}
        self.assertTrue({"login-identifier", "login-password", "signup-username", "signup-email",
                         "signup-password", "signup-confirm", "forgot-identifier"} <= keys)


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
            (dict(username="shiv", email=""), "enter your email"),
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


class EmailVerificationUiTests(AppAuthTestCase):
    def infos(self, at):
        return [i.value for i in at.info]

    def test_sign_up_sends_a_code_and_asks_for_it(self):
        at = self.new_app()
        self.sign_up(at, "shiv", email="Shiv@Example.com", verify=False)
        self.assertIsNone(self.user(at))  # not logged in until verified
        self.assertTrue(self.on_step(at, "verify-code"))
        self.assertEqual(self.outbox()[-1]["to"], "shiv@example.com")
        self.assertTrue(any("s**v@example.com" in m.value for m in at.markdown))
        self.assertTrue(any("Test mode" in i for i in self.infos(at)))

    def test_correct_code_logs_in(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        self.enter_code(at, self.last_code())
        self.assertEqual(self.user(at)["username"], "shiv")
        self.assertFalse(self.on_step(at, "verify-code"))  # window closed

    def test_wrong_code_shows_an_error(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        wrong = f"{(int(self.last_code()) + 1) % 1_000_000:06d}"
        self.enter_code(at, wrong)
        self.assertIsNone(self.user(at))
        self.assertTrue(any("incorrect or has expired" in e for e in self.errors(at)))

    def test_resend_too_soon_shows_a_wait_message(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        at.button(key="verify-resend").click().run()
        self.assertTrue(any("wait" in e for e in self.errors(at)))
        self.assertEqual(len(self.outbox()), 1)

    def test_back_returns_to_the_tabs(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        at.button(key="verify-back").click().run()
        self.assertTrue(self.on_step(at, "login-identifier"))

    def test_unverified_login_asks_for_the_code(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        at.button(key="verify-back").click().run()
        self.log_in(at, "shiv")
        self.assertIsNone(self.user(at))
        self.assertTrue(self.on_step(at, "verify-code"))
        self.enter_code(at, self.last_code())
        self.assertEqual(self.user(at)["username"], "shiv")

    def test_wrong_password_for_unverified_account_does_not_send_a_code(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        at.button(key="verify-back").click().run()
        sent = len(self.outbox())
        self.log_in(at, "shiv", "Wrong12345")
        self.assertIn("Incorrect username/email or password.", self.errors(at))
        self.assertEqual(len(self.outbox()), sent)

    def test_older_account_without_email_must_add_one(self):
        from model import auth
        db = self.db()
        db.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                   "VALUES ('legacy', 'legacy', ?, '2026-01-01')", (auth.hash_password(PASSWORD),))
        at = self.new_app()
        self.log_in(at, "legacy")
        self.assertTrue(self.on_step(at, "add-email"))
        at.text_input(key="add-email").set_value("legacy@example.com")
        self.click(at, "Send code")
        self.assertTrue(self.on_step(at, "verify-code"))
        self.enter_code(at, self.last_code())
        self.assertEqual(self.user(at)["email"], "legacy@example.com")

    def test_closing_the_window_cancels_the_flow(self):
        at = self.new_app()
        self.sign_up(at, "shiv", verify=False)
        at.session_state["auth_open"] = False  # what dismissing the window does
        at.run()
        self.assertFalse(self.on_step(at, "verify-code"))
        self.chat(at, "hi")
        self.assertFalse(self.on_step(at, "verify-code"))  # doesn't pop up again


class ForgotPasswordUiTests(AppAuthTestCase):
    def setUp(self):
        super().setUp()
        at = self.new_app()
        self.sign_up(at, "shiv", email="shiv@example.com")
        self.log_out(at)
        self.mailer_count = len(self.outbox())

    def request_reset(self, at, identifier):
        self.open_dialog(at)
        at.text_input(key="forgot-identifier").set_value(identifier)
        self.click(at, "Send reset code")

    def set_new_password(self, at, code, new="Moonlight77", confirm=None):
        at.text_input(key="reset-code").set_value(code)
        at.text_input(key="reset-password").set_value(new)
        at.text_input(key="reset-confirm").set_value(new if confirm is None else confirm)
        self.click(at, "Set new password")

    def test_full_reset_flow(self):
        at = self.new_app()
        self.request_reset(at, "shiv@example.com")
        self.assertTrue(self.on_step(at, "reset-code"))
        self.assertEqual(self.outbox()[-1]["to"], "shiv@example.com")
        self.set_new_password(at, self.last_code())
        self.assertEqual(self.user(at)["username"], "shiv")  # logged in
        self.log_out(at)
        self.log_in(at, "shiv", PASSWORD)
        self.assertIsNone(self.user(at))
        self.log_in(at, "shiv", "Moonlight77")
        self.assertEqual(self.user(at)["username"], "shiv")

    def test_unknown_account_looks_the_same_and_sends_nothing(self):
        at = self.new_app()
        self.request_reset(at, "nobody@example.com")
        self.assertTrue(self.on_step(at, "reset-code"))
        self.assertTrue(any("If an account" in i.value for i in at.info))
        self.assertEqual(len(self.outbox()), self.mailer_count)

    def test_wrong_code(self):
        at = self.new_app()
        self.request_reset(at, "shiv")
        wrong = f"{(int(self.last_code()) + 1) % 1_000_000:06d}"
        self.set_new_password(at, wrong)
        self.assertIsNone(self.user(at))
        self.assertTrue(any("incorrect or has expired" in e for e in self.errors(at)))

    def test_weak_or_mismatched_new_password(self):
        at = self.new_app()
        self.request_reset(at, "shiv")
        code = self.last_code()
        self.set_new_password(at, code, new="short1")
        self.assertTrue(any("at least 8" in e for e in self.errors(at)))
        self.set_new_password(at, code, confirm="Different99")
        self.assertTrue(any("don't match" in e for e in self.errors(at)))
        self.set_new_password(at, code)  # same code still works
        self.assertEqual(self.user(at)["username"], "shiv")

    def test_empty_identifier(self):
        at = self.new_app()
        self.request_reset(at, "")
        self.assertTrue(any("username or email" in e for e in self.errors(at)))


class EmailNotSetUpUiTests(AppAuthTestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("EMAIL_DEV_MODE", None)
        os.environ["SMTP_USER"] = ""
        os.environ["SMTP_PASSWORD"] = ""
        mailer._shared = None

    def tearDown(self):
        os.environ.pop("SMTP_USER", None)
        os.environ.pop("SMTP_PASSWORD", None)
        super().tearDown()

    def test_sign_up_and_reset_are_disabled_with_a_clear_message(self):
        at = self.new_app()
        self.open_dialog(at)
        self.assertTrue(any("isn't set up" in w.value for w in at.warning))
        self.sign_up(at, "shiv", verify=False)
        self.assertTrue(any("unavailable until email is set up" in e for e in self.errors(at)))
        self.assertEqual(self.db().query("SELECT id FROM users"), [])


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
        self.assertTrue(any(s.value.startswith("Password updated.") for s in self.at.sidebar.success))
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
