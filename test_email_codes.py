"""Tests for email verification, forgot password and sending email.

Run:  python -m unittest test_email_codes -v
No real email is sent: a fake mailer records the messages.
"""

import re
import smtplib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from model import auth
from model.auth import AuthError, EmailNotVerified
from model.database import Database
from model.mailer import EmailError, Mailer, code_email

PASSWORD = "Sunrise2026"
NEW_PASSWORD = "Moonlight77"


class FakeMailer:
    dev_mode = False

    def __init__(self):
        self.sent = []

    def send(self, to, subject, text, html=None):
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html})

    def last_code(self):
        return re.search(r"\b(\d{6})\b", self.sent[-1]["text"]).group(1)


class CodeTestCase(unittest.TestCase):
    def setUp(self):
        self.db = Database(sqlite_path=":memory:")
        self.mailer = FakeMailer()
        self.now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        self.user = auth.sign_up(self.db, "shiv", PASSWORD, PASSWORD, "Shiv@Example.com")

    def later(self, **delta):
        return self.now + timedelta(**delta)

    def send(self, purpose="verify", **delta):
        auth.send_code(self.db, self.mailer, self.user.id, purpose, now=self.later(**delta))
        return self.mailer.last_code()

    def wrong_code(self, code):
        return f"{(int(code) + 1) % 1_000_000:06d}"


class VerificationTests(CodeTestCase):
    def test_unverified_user_cannot_log_in(self):
        with self.assertRaises(EmailNotVerified) as caught:
            auth.log_in(self.db, "shiv", PASSWORD)
        self.assertEqual(caught.exception.user.id, self.user.id)
        self.assertEqual(caught.exception.user.email, "shiv@example.com")

    def test_unverified_user_with_wrong_password_gets_the_normal_error(self):
        with self.assertRaises(AuthError) as caught:
            auth.log_in(self.db, "shiv", "Wrong12345")
        self.assertNotIsInstance(caught.exception, EmailNotVerified)
        self.assertEqual(str(caught.exception), auth.WRONG_LOGIN)

    def test_code_is_emailed_to_the_account_address(self):
        code = self.send()
        email = self.mailer.sent[-1]
        self.assertEqual(email["to"], "shiv@example.com")
        self.assertIn(code, email["subject"])
        self.assertIn(code, email["text"])
        self.assertIn(code, email["html"])
        self.assertIn("expires in 10 minutes", email["text"])
        self.assertRegex(code, r"^\d{6}$")

    def test_codes_are_stored_hashed(self):
        code = self.send()
        stored = self.db.query("SELECT code_hash FROM email_codes")
        self.assertEqual(len(stored), 1)
        self.assertNotIn(code, stored[0]["code_hash"])
        self.assertEqual(len(stored[0]["code_hash"]), 64)

    def test_correct_code_verifies_and_allows_login(self):
        code = self.send()
        user = auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=1))
        self.assertTrue(user.email_verified)
        self.assertEqual(auth.log_in(self.db, "shiv", PASSWORD).id, self.user.id)

    def test_spaces_and_dashes_in_the_code_are_ignored(self):
        code = self.send()
        auth.verify_email(self.db, self.user.id, f" {code[:3]} - {code[3:]} ", now=self.later(minutes=1))
        self.assertTrue(auth.log_in(self.db, "shiv", PASSWORD).email_verified)

    def test_wrong_or_malformed_codes_are_rejected(self):
        code = self.send()
        # 4 tries: a 5th would hit the attempt limit (tested separately)
        for bad in [self.wrong_code(code), "abcdef", "12345", "1234567"]:
            with self.subTest(code=bad), self.assertRaisesRegex(AuthError, "incorrect or has expired"):
                auth.verify_email(self.db, self.user.id, bad, now=self.later(minutes=1))

    def test_five_wrong_codes_block_the_code(self):
        code = self.send()
        for attempt in range(auth.CODE_MAX_ATTEMPTS - 1):
            with self.assertRaisesRegex(AuthError, "incorrect"):
                auth.verify_email(self.db, self.user.id, self.wrong_code(code), now=self.later(minutes=1))
        with self.assertRaisesRegex(AuthError, "Too many wrong codes"):
            auth.verify_email(self.db, self.user.id, self.wrong_code(code), now=self.later(minutes=1))
        # Even the right code no longer works
        with self.assertRaisesRegex(AuthError, "Too many wrong codes"):
            auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=1))

    def test_code_expires_after_ten_minutes(self):
        code = self.send()
        with self.assertRaisesRegex(AuthError, "expired"):
            auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=auth.CODE_MINUTES))
        # ... but works just before
        code = self.send(minutes=2)
        auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=11, seconds=59))

    def test_a_code_works_only_once(self):
        code = self.send()
        auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=1))
        with self.assertRaisesRegex(AuthError, "incorrect or has expired"):
            auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=2))

    def test_a_new_code_replaces_the_old_one(self):
        old = self.send()
        new = self.send(minutes=2)
        if old != new:
            with self.assertRaises(AuthError):
                auth.verify_email(self.db, self.user.id, old, now=self.later(minutes=3))
        auth.verify_email(self.db, self.user.id, new, now=self.later(minutes=3))

    def test_must_wait_sixty_seconds_between_codes(self):
        self.send()
        with self.assertRaisesRegex(AuthError, r"wait \d+ seconds"):
            self.send(seconds=30)
        self.assertEqual(len(self.mailer.sent), 1)
        self.send(seconds=auth.CODE_COOLDOWN_SECONDS)
        self.assertEqual(len(self.mailer.sent), 2)

    def test_wait_applies_per_kind_of_code(self):
        self.send("verify")
        self.send("reset", seconds=5)  # a reset right after verifying is allowed
        self.assertEqual(len(self.mailer.sent), 2)
        with self.assertRaisesRegex(AuthError, "wait"):
            self.send("reset", seconds=10)

    def test_at_most_five_codes_per_hour(self):
        for i in range(auth.CODES_PER_HOUR):
            self.send(minutes=2 * i)
        with self.assertRaisesRegex(AuthError, "Too many codes"):
            self.send(minutes=20)
        self.send(minutes=61)  # an hour after the first one
        self.assertEqual(len(self.mailer.sent), auth.CODES_PER_HOUR + 1)

    def test_codes_belong_to_one_user(self):
        other = auth.sign_up(self.db, "other", PASSWORD, PASSWORD, "other@example.com")
        code = self.send()
        with self.assertRaises(AuthError):
            auth.verify_email(self.db, other.id, code, now=self.later(minutes=1))

    def test_verify_codes_cannot_reset_passwords(self):
        code = self.send("verify")
        with self.assertRaisesRegex(AuthError, "incorrect or has expired"):
            auth.reset_password(self.db, "shiv", code, NEW_PASSWORD, NEW_PASSWORD, now=self.later(minutes=1))

    def test_account_without_email_cannot_get_a_code(self):
        self.db.execute("UPDATE users SET email = NULL WHERE id = ?", (self.user.id,))
        with self.assertRaisesRegex(AuthError, "no email"):
            self.send()


class OlderAccountTests(CodeTestCase):
    """Accounts created when email was optional."""

    def setUp(self):
        super().setUp()
        self.db.execute("UPDATE users SET email = NULL, email_verified = 0 WHERE id = ?", (self.user.id,))

    def test_login_asks_for_verification_and_has_no_email(self):
        with self.assertRaises(EmailNotVerified) as caught:
            auth.log_in(self.db, "shiv", PASSWORD)
        self.assertIsNone(caught.exception.user.email)

    def test_add_email_then_verify(self):
        self.assertEqual(auth.set_email(self.db, self.user.id, " New@Example.com "), "new@example.com")
        code = self.send()
        self.assertEqual(self.mailer.sent[-1]["to"], "new@example.com")
        auth.verify_email(self.db, self.user.id, code, now=self.later(minutes=1))
        self.assertTrue(auth.log_in(self.db, "new@example.com", PASSWORD).email_verified)

    def test_cannot_take_someone_elses_email(self):
        auth.sign_up(self.db, "other", PASSWORD, PASSWORD, "taken@example.com")
        with self.assertRaisesRegex(AuthError, "already exists"):
            auth.set_email(self.db, self.user.id, "TAKEN@example.com")

    def test_invalid_email_is_rejected(self):
        for email in ["", "not-an-email"]:
            with self.subTest(email=email), self.assertRaises(AuthError):
                auth.set_email(self.db, self.user.id, email)

    def test_changing_the_email_cancels_codes_for_the_old_one(self):
        auth.set_email(self.db, self.user.id, "first@example.com")
        old_code = self.send()
        auth.set_email(self.db, self.user.id, "second@example.com")
        with self.assertRaises(AuthError):
            auth.verify_email(self.db, self.user.id, old_code, now=self.later(minutes=1))


class PasswordResetTests(CodeTestCase):
    def setUp(self):
        super().setUp()
        auth.verify_email(self.db, self.user.id, self.send(), now=self.later(seconds=5))
        self.mailer.sent.clear()

    def request(self, identifier="shiv", **delta):
        return auth.request_password_reset(self.db, self.mailer, identifier, now=self.later(**delta))

    def reset(self, code, identifier="shiv", new=NEW_PASSWORD, confirm=None, **delta):
        return auth.reset_password(self.db, identifier, code, new, new if confirm is None else confirm,
                                   now=self.later(**delta))

    def test_reset_code_is_emailed(self):
        self.assertEqual(self.request(minutes=2), auth.RESET_SENT)
        email = self.mailer.sent[-1]
        self.assertEqual(email["to"], "shiv@example.com")
        self.assertIn("password reset", email["subject"])

    def test_request_by_username_or_email_any_case(self):
        for i, identifier in enumerate(["shiv", "SHIV", "shiv@example.com", " Shiv@Example.COM "]):
            with self.subTest(identifier=identifier):
                self.request(identifier, minutes=2 + 2 * i)
        self.assertEqual(len(self.mailer.sent), 4)

    def test_unknown_account_gets_the_same_answer_and_no_email(self):
        for identifier in ["nobody", "nobody@example.com"]:
            self.assertEqual(self.request(identifier, minutes=2), auth.RESET_SENT)
        self.assertEqual(self.mailer.sent, [])

    def test_too_many_requests_still_gets_the_same_answer(self):
        self.request(minutes=2)
        self.assertEqual(self.request(minutes=2, seconds=10), auth.RESET_SENT)  # silently skipped
        self.assertEqual(len(self.mailer.sent), 1)

    def test_empty_identifier(self):
        with self.assertRaisesRegex(AuthError, "username or email"):
            self.request("  ")

    def test_reset_with_the_right_code(self):
        self.request(minutes=2)
        user = self.reset(self.mailer.last_code(), minutes=3)
        self.assertEqual(user.id, self.user.id)
        self.assertEqual(auth.log_in(self.db, "shiv", NEW_PASSWORD).id, self.user.id)
        with self.assertRaises(AuthError):
            auth.log_in(self.db, "shiv", PASSWORD)

    def test_reset_using_email_as_identifier(self):
        self.request("shiv@example.com", minutes=2)
        self.reset(self.mailer.last_code(), identifier="SHIV@example.com", minutes=3)
        self.assertEqual(auth.log_in(self.db, "shiv", NEW_PASSWORD).id, self.user.id)

    def test_reset_unlocks_a_locked_account(self):
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            with self.assertRaises(AuthError):
                auth.log_in(self.db, "shiv", "Wrong12345", now=self.later(minutes=1))
        self.request(minutes=2)
        self.reset(self.mailer.last_code(), minutes=3)
        self.assertEqual(auth.log_in(self.db, "shiv", NEW_PASSWORD, now=self.later(minutes=4)).id,
                         self.user.id)

    def test_reset_also_verifies_the_email(self):
        self.db.execute("UPDATE users SET email_verified = 0 WHERE id = ?", (self.user.id,))
        self.request(minutes=2)
        self.reset(self.mailer.last_code(), minutes=3)
        self.assertTrue(auth.log_in(self.db, "shiv", NEW_PASSWORD).email_verified)

    def test_wrong_code(self):
        self.request(minutes=2)
        with self.assertRaisesRegex(AuthError, "incorrect or has expired"):
            self.reset(self.wrong_code(self.mailer.last_code()), minutes=3)
        self.assertEqual(auth.log_in(self.db, "shiv", PASSWORD).id, self.user.id)

    def test_expired_code(self):
        self.request(minutes=2)
        with self.assertRaisesRegex(AuthError, "expired"):
            self.reset(self.mailer.last_code(), minutes=2 + auth.CODE_MINUTES)

    def test_code_works_only_once(self):
        self.request(minutes=2)
        code = self.mailer.last_code()
        self.reset(code, minutes=3)
        with self.assertRaisesRegex(AuthError, "incorrect or has expired"):
            self.reset(code, new="Starlight88", minutes=4)

    def test_five_wrong_codes_block_the_reset(self):
        self.request(minutes=2)
        code = self.mailer.last_code()
        for _ in range(auth.CODE_MAX_ATTEMPTS):
            with self.assertRaises(AuthError):
                self.reset(self.wrong_code(code), minutes=3)
        with self.assertRaisesRegex(AuthError, "Too many wrong codes"):
            self.reset(code, minutes=3)

    def test_weak_new_password_is_rejected_without_using_up_the_code(self):
        self.request(minutes=2)
        code = self.mailer.last_code()
        for weak, message in [("short1", "at least 8"), ("password123", "too common"),
                              ("shiv12345", "username")]:
            with self.subTest(weak=weak), self.assertRaisesRegex(AuthError, message):
                self.reset(code, new=weak, minutes=3)
        with self.assertRaisesRegex(AuthError, "don't match"):
            self.reset(code, confirm="Different99", minutes=3)
        self.reset(code, minutes=3)  # the code still works afterwards

    def test_unknown_account_gets_the_same_error(self):
        with self.assertRaises(AuthError) as caught:
            self.reset("123456", identifier="nobody", minutes=3)
        self.assertEqual(str(caught.exception), auth.BAD_CODE)

    def test_reset_code_of_another_user_does_not_work(self):
        other = auth.sign_up(self.db, "other", PASSWORD, PASSWORD, "other@example.com")
        auth.request_password_reset(self.db, self.mailer, "other", now=self.later(minutes=2))
        with self.assertRaises(AuthError):
            self.reset(self.mailer.last_code(), identifier="shiv", minutes=3)
        self.assertIsNotNone(other)

    def test_deleting_the_account_removes_its_codes(self):
        self.request(minutes=2)
        auth.delete_account(self.db, self.user.id, PASSWORD)
        self.assertEqual(self.db.query("SELECT id FROM email_codes"), [])


class MailerTests(unittest.TestCase):
    def test_dev_mode_keeps_emails_instead_of_sending(self):
        mailer = Mailer(dev_mode=True)
        self.assertTrue(mailer.configured)
        with mock.patch("smtplib.SMTP") as smtp:
            mailer.send("a@example.com", "Hi", "Body")
        smtp.assert_not_called()
        self.assertEqual(mailer.outbox[0]["to"], "a@example.com")

    def test_dev_mode_is_off_unless_turned_on(self):
        with mock.patch.dict("os.environ", {}, clear=False), \
             mock.patch("model.mailer._setting", side_effect=lambda name, default=None: default):
            mailer = Mailer.from_settings()
        self.assertFalse(mailer.dev_mode)
        self.assertFalse(mailer.configured)

    def test_dev_mode_setting_values(self):
        for value, expected in [("true", True), ("1", True), ("yes", True), ("false", False),
                                ("0", False), ("", False)]:
            with self.subTest(value=value), mock.patch(
                    "model.mailer._setting",
                    side_effect=lambda name, default=None, v=value: v if name == "EMAIL_DEV_MODE" else default):
                self.assertEqual(Mailer.from_settings().dev_mode, expected)

    def test_unconfigured_mailer_refuses_to_send(self):
        with self.assertRaisesRegex(EmailError, "isn't set up"):
            Mailer().send("a@example.com", "Hi", "Body")

    def test_sends_through_smtp_with_tls(self):
        mailer = Mailer(user="bot@gmail.com", password="abcd efgh ijkl mnop")
        with mock.patch("smtplib.SMTP") as smtp:
            mailer.send("user@example.com", "Subject", "Text", "<b>Html</b>")
        smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=20)
        session = smtp.return_value.__enter__.return_value
        session.starttls.assert_called_once()
        session.login.assert_called_once_with("bot@gmail.com", "abcdefghijklmnop")  # spaces removed
        message = session.send_message.call_args[0][0]
        self.assertEqual(message["To"], "user@example.com")
        self.assertEqual(message["Subject"], "Subject")
        self.assertIn("ShivAI", message["From"])
        self.assertTrue(message.is_multipart())

    def test_friendly_errors(self):
        mailer = Mailer(user="bot@gmail.com", password="secret")
        cases = [(smtplib.SMTPAuthenticationError(535, b"bad"), "login was rejected"),
                 (smtplib.SMTPRecipientsRefused({}), "address was rejected"),
                 (OSError("network down"), "try again")]
        for error, message in cases:
            with self.subTest(error=type(error).__name__), mock.patch("smtplib.SMTP") as smtp:
                smtp.return_value.__enter__.return_value.send_message.side_effect = error
                with self.assertRaisesRegex(EmailError, message):
                    mailer.send("user@example.com", "S", "T")

    def test_password_is_not_in_error_messages(self):
        mailer = Mailer(user="bot@gmail.com", password="supersecret")
        with mock.patch("smtplib.SMTP", side_effect=OSError("boom")):
            with self.assertRaises(EmailError) as caught:
                mailer.send("user@example.com", "S", "T")
        self.assertNotIn("supersecret", str(caught.exception))

    def test_email_texts(self):
        subject, text, html = code_email("123456", "verify", 10)
        self.assertIn("123456", subject)
        self.assertIn("verify", text)
        subject, text, html = code_email("654321", "reset", 10)
        self.assertIn("reset", subject)
        self.assertIn("didn't ask", text)
        self.assertIn("654321", html)


class DatabaseUpgradeTests(unittest.TestCase):
    def test_old_database_gets_the_new_column_and_old_users_must_verify(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            old = sqlite3.connect(path)
            old.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, email TEXT UNIQUE,
                password_hash TEXT NOT NULL, created_at TEXT NOT NULL, last_login TEXT,
                failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT)""")
            old.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                        "VALUES ('legacy', 'legacy', ?, '2026-01-01')", (auth.hash_password(PASSWORD),))
            old.commit()
            old.close()

            db = Database(sqlite_path=path)
            columns = {row["name"] for row in db.query("PRAGMA table_info(users)")}
            self.assertIn("email_verified", columns)
            with self.assertRaises(EmailNotVerified):
                auth.log_in(db, "legacy", PASSWORD)
            Database(sqlite_path=path)._connection.close()  # opening again is harmless
            db._connection.close()


if __name__ == "__main__":
    unittest.main(verbosity=1)
