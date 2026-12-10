"""Tests for "Remember me" (staying logged in after a page refresh).

Run:  python -m unittest test_sessions -v
"""

import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import model.database as database
import model.mailer as mailer
from model import auth
from model.database import Database

PASSWORD = "Sunrise2026"


def verified_user(db, name="shiv"):
    user = auth.sign_up(db, name, PASSWORD, PASSWORD, f"{name}@example.com")
    db.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user.id,))
    return user


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(sqlite_path=":memory:")
        self.user = verified_user(self.db)
        self.now = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)

    def test_session_logs_the_user_back_in(self):
        token = auth.create_session(self.db, self.user.id, now=self.now)
        self.assertEqual(auth.user_from_session(self.db, token, now=self.now).id, self.user.id)

    def test_keys_are_long_random_and_stored_hashed(self):
        first = auth.create_session(self.db, self.user.id)
        second = auth.create_session(self.db, self.user.id)
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 40)
        stored = [r["token_hash"] for r in self.db.query("SELECT token_hash FROM sessions")]
        self.assertNotIn(first, stored)
        self.assertTrue(all(len(h) == 64 for h in stored))

    def test_unknown_empty_or_huge_keys_are_rejected(self):
        auth.create_session(self.db, self.user.id)
        for token in [None, "", "not-a-real-key", "x" * 5000]:
            self.assertIsNone(auth.user_from_session(self.db, token))

    def test_session_expires_after_30_days(self):
        token = auth.create_session(self.db, self.user.id, now=self.now)
        self.assertIsNotNone(auth.user_from_session(self.db, token, now=self.now + timedelta(days=29)))
        self.assertIsNone(auth.user_from_session(self.db, token, now=self.now + timedelta(days=30)))
        self.assertEqual(self.db.query("SELECT id FROM sessions"), [])  # expired ones are removed

    def test_last_used_is_updated(self):
        token = auth.create_session(self.db, self.user.id, now=self.now)
        auth.user_from_session(self.db, token, now=self.now + timedelta(days=3))
        row = self.db.query_one("SELECT last_used FROM sessions")
        self.assertTrue(row["last_used"].startswith("2026-12-11"))

    def test_log_out_ends_only_this_browser(self):
        phone = auth.create_session(self.db, self.user.id)
        laptop = auth.create_session(self.db, self.user.id)
        auth.end_session(self.db, phone)
        self.assertIsNone(auth.user_from_session(self.db, phone))
        self.assertIsNotNone(auth.user_from_session(self.db, laptop))

    def test_log_out_everywhere(self):
        phone = auth.create_session(self.db, self.user.id)
        laptop = auth.create_session(self.db, self.user.id)
        other_user = verified_user(self.db, "other")
        theirs = auth.create_session(self.db, other_user.id)
        auth.end_all_sessions(self.db, self.user.id)
        self.assertIsNone(auth.user_from_session(self.db, phone))
        self.assertIsNone(auth.user_from_session(self.db, laptop))
        self.assertIsNotNone(auth.user_from_session(self.db, theirs))

    def test_changing_the_password_ends_all_sessions(self):
        token = auth.create_session(self.db, self.user.id)
        auth.change_password(self.db, self.user.id, PASSWORD, "Moonlight77", "Moonlight77")
        self.assertIsNone(auth.user_from_session(self.db, token))

    def test_resetting_the_password_ends_all_sessions(self):
        token = auth.create_session(self.db, self.user.id)
        fake = mock.Mock(dev_mode=False)
        auth.request_password_reset(self.db, fake, "shiv")
        code = re.search(r"\b(\d{6})\b", fake.send.call_args[0][2]).group(1)
        auth.reset_password(self.db, "shiv", code, "Moonlight77", "Moonlight77")
        self.assertIsNone(auth.user_from_session(self.db, token))

    def test_deleting_the_account_ends_all_sessions(self):
        auth.create_session(self.db, self.user.id)
        auth.delete_account(self.db, self.user.id, PASSWORD)
        self.assertEqual(self.db.query("SELECT id FROM sessions"), [])

    def test_unverified_accounts_are_not_restored(self):
        token = auth.create_session(self.db, self.user.id)
        self.db.execute("UPDATE users SET email_verified = 0 WHERE id = ?", (self.user.id,))
        self.assertIsNone(auth.user_from_session(self.db, token))

    def test_open_tabs_end_with_all_logins(self):
        logged_in_at = self.now
        self.assertTrue(auth.still_logged_in(self.db, self.user.id, logged_in_at))
        auth.end_all_sessions(self.db, self.user.id, now=self.now + timedelta(minutes=5))
        self.assertFalse(auth.still_logged_in(self.db, self.user.id, logged_in_at))
        # a tab that logged in afterwards is fine
        self.assertTrue(auth.still_logged_in(self.db, self.user.id, self.now + timedelta(minutes=6)))

    def test_deleted_accounts_are_not_logged_in(self):
        auth.delete_account(self.db, self.user.id, PASSWORD)
        self.assertFalse(auth.still_logged_in(self.db, self.user.id, self.now))


class RememberMeUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SHIVAI_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        os.environ["EMAIL_DEV_MODE"] = "true"
        os.environ["SHIVAI_OFFLINE"] = "1"
        database._shared = None
        mailer._shared = None
        self.user = verified_user(database.get_database())

    def tearDown(self):
        if database._shared is not None:
            database._shared._connection.close()
        database._shared = None
        mailer._shared = None
        for name in ("SHIVAI_DB_PATH", "EMAIL_DEV_MODE", "SHIVAI_OFFLINE"):
            os.environ.pop(name, None)
        self.tmp.cleanup()

    def browser(self, cookie=None):
        """A fresh visit, optionally with a key saved in the browser."""
        with mock.patch("account_ui._sync_browser", return_value=cookie):
            return AppTest.from_file("app.py", default_timeout=180).run()

    def saved_in_browser(self, at):
        """What the app asked the browser to hold (a key, "" = remove, None = untouched)."""
        return at.session_state["browser_token"] if "browser_token" in at.session_state else None

    def log_in(self, at, remember=True):
        at.sidebar.button(key="open-auth").click().run()
        at.text_input(key="login-identifier").set_value("shiv")
        at.text_input(key="login-password").set_value(PASSWORD)
        if not remember:
            at.checkbox(key="login-remember").uncheck()
        next(b for b in at.button if b.label == "Log in").click().run()

    def logged_in_user(self, at):
        return at.session_state["user"] if "user" in at.session_state else None

    def test_remember_me_is_ticked_by_default(self):
        at = self.browser()
        at.sidebar.button(key="open-auth").click().run()
        self.assertTrue(at.checkbox(key="login-remember").value)

    def test_login_with_remember_me_creates_a_session(self):
        at = self.browser()
        self.log_in(at)
        token = at.session_state["session_token"]
        self.assertIsNotNone(auth.user_from_session(database.get_database(), token))
        self.assertEqual(self.saved_in_browser(at), token)

    def test_login_without_remember_me_creates_no_session(self):
        at = self.browser()
        self.log_in(at, remember=False)
        self.assertIsNotNone(self.logged_in_user(at))
        self.assertEqual(database.get_database().query("SELECT id FROM sessions"), [])
        self.assertIsNone(self.saved_in_browser(at))

    def test_returning_browser_is_logged_in_automatically(self):
        token = auth.create_session(database.get_database(), self.user.id)
        at = self.browser(cookie=token)
        self.assertEqual(self.logged_in_user(at)["username"], "shiv")
        self.assertIn("👤 **shiv**", [m.value for m in at.sidebar.markdown])

    def test_bad_or_expired_cookie_stays_a_guest(self):
        at = self.browser(cookie="made-up-key")
        self.assertIsNone(self.logged_in_user(at))
        self.assertEqual(self.saved_in_browser(at), "")  # the bad key is removed

    def test_log_out_ends_the_session(self):
        token = auth.create_session(database.get_database(), self.user.id)
        at = self.browser(cookie=token)
        with mock.patch("account_ui._sync_browser", return_value=token):
            at.sidebar.button(key="logout").click().run()
        self.assertIsNone(self.logged_in_user(at))
        self.assertEqual(self.saved_in_browser(at), "")
        self.assertIsNone(auth.user_from_session(database.get_database(), token))
        # Coming back with the old cookie no longer logs in
        self.assertIsNone(self.logged_in_user(self.browser(cookie=token)))

    def test_log_out_of_all_devices(self):
        db = database.get_database()
        phone = auth.create_session(db, self.user.id)
        laptop = auth.create_session(db, self.user.id)
        at = self.browser(cookie=laptop)
        at.sidebar.button(key="logout-everywhere").click().run()
        self.assertIsNone(self.logged_in_user(at))
        self.assertIsNone(auth.user_from_session(db, phone))
        self.assertIsNone(auth.user_from_session(db, laptop))

    def test_log_out_of_all_devices_also_ends_open_tabs(self):
        other_tab = self.browser()
        self.log_in(other_tab, remember=False)          # no saved key: only the open tab
        this_tab = self.browser()
        self.log_in(this_tab, remember=False)
        this_tab.sidebar.button(key="logout-everywhere").click().run()
        other_tab.run()
        self.assertIsNone(self.logged_in_user(other_tab))
        self.assertEqual([e.value for e in other_tab.exception], [])

    def test_password_change_ends_other_tabs_but_not_this_one(self):
        other_tab = self.browser()
        self.log_in(other_tab, remember=False)
        this_tab = self.browser()
        self.log_in(this_tab, remember=False)
        this_tab.sidebar.text_input(key="cp-current").set_value(PASSWORD)
        this_tab.sidebar.text_input(key="cp-new").set_value("Moonlight2027")
        this_tab.sidebar.text_input(key="cp-confirm").set_value("Moonlight2027")
        next(b for b in this_tab.sidebar.button if b.label == "Update password").click().run()
        this_tab.run()
        self.assertEqual(self.logged_in_user(this_tab)["username"], "shiv")
        other_tab.run()
        self.assertIsNone(self.logged_in_user(other_tab))


if __name__ == "__main__":
    unittest.main(verbosity=1)
