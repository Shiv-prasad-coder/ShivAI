"""Tests for sign-up, login, password storage, account changes and chat history.

Run:  python -m unittest test_auth -v      (or just: python test_auth.py)
Each test uses a fresh in-memory SQLite database.
"""

import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone

from model import auth
import re

from model.auth import AuthError, change_password, delete_account, log_in
from model.auth import sign_up as real_sign_up
from model.database import Database

GOOD_PASSWORD = "Sunrise2026"


def sign_up(db, username, password, confirm=None, email=None, verified=True):
    """Test helper: sign up with a made-up email, already verified (verification
    itself is tested in test_email_codes.py)."""
    if email is None:
        email = f"{re.sub(r'[^a-z0-9]', '', str(username).lower()) or 'user'}@example.com"
    user = real_sign_up(db, username, password, confirm, email)
    if verified:
        db.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user.id,))
        user.email_verified = True
    return user


def fresh_db():
    return Database(sqlite_path=":memory:")


class PasswordHashingTests(unittest.TestCase):
    def test_hash_has_algorithm_iterations_salt_and_digest(self):
        algorithm, iterations, salt, digest = auth.hash_password(GOOD_PASSWORD).split("$")
        self.assertEqual(algorithm, "pbkdf2_sha256")
        self.assertGreaterEqual(int(iterations), 100_000)
        self.assertEqual(len(salt), 32)
        self.assertEqual(len(digest), 64)

    def test_password_is_not_stored_in_plain_text(self):
        self.assertNotIn(GOOD_PASSWORD, auth.hash_password(GOOD_PASSWORD))

    def test_same_password_gets_different_salts(self):
        self.assertNotEqual(auth.hash_password(GOOD_PASSWORD), auth.hash_password(GOOD_PASSWORD))

    def test_correct_password_verifies(self):
        self.assertTrue(auth.verify_password(GOOD_PASSWORD, auth.hash_password(GOOD_PASSWORD)))

    def test_wrong_password_fails(self):
        stored = auth.hash_password(GOOD_PASSWORD)
        self.assertFalse(auth.verify_password("Sunrise2027", stored))
        self.assertFalse(auth.verify_password("", stored))

    def test_passwords_are_case_sensitive(self):
        self.assertFalse(auth.verify_password(GOOD_PASSWORD.lower(), auth.hash_password(GOOD_PASSWORD)))

    def test_unicode_password(self):
        password = "पासवर्ड123abc"
        self.assertTrue(auth.verify_password(password, auth.hash_password(password)))

    def test_malformed_or_tampered_hash_fails_safely(self):
        stored = auth.hash_password(GOOD_PASSWORD)
        for bad in ["", "garbage", None, "md5$1$salt$abc", stored[:-1] + ("0" if stored[-1] != "0" else "1")]:
            self.assertFalse(auth.verify_password(GOOD_PASSWORD, bad))


class UsernameRuleTests(unittest.TestCase):
    def test_valid_usernames(self):
        for name in ["shiv", "Shiv_Prasad", "a12", "user_2026", "abcdefghijklmnopqrst"]:
            self.assertEqual(auth.validate_username(name), name)

    def test_surrounding_spaces_are_trimmed(self):
        self.assertEqual(auth.validate_username("  shiv  "), "shiv")

    def test_invalid_usernames(self):
        cases = {
            "": "choose a username", "ab": "3–20", "a" * 21: "3–20", "1shiv": "start with a letter",
            "_shiv": "start with a letter", "shiv prasad": "letters, numbers", "shiv!": "letters, numbers",
            "shiv@x": "letters, numbers", "shiv-p": "letters, numbers", "शिव": "letters, numbers",
            None: "choose a username",
        }
        for name, message in cases.items():
            with self.subTest(name=name), self.assertRaises(AuthError) as caught:
                auth.validate_username(name)
            self.assertIn(message, str(caught.exception))

    def test_reserved_usernames(self):
        for name in ["admin", "Admin", "ROOT", "shivai", "guest"]:
            with self.subTest(name=name), self.assertRaisesRegex(AuthError, "reserved"):
                auth.validate_username(name)


class EmailRuleTests(unittest.TestCase):
    def test_email_is_optional(self):
        self.assertIsNone(auth.validate_email(""))
        self.assertIsNone(auth.validate_email(None))
        self.assertIsNone(auth.validate_email("   "))

    def test_valid_email_is_lowercased(self):
        self.assertEqual(auth.validate_email(" Shiv.P@Example.COM "), "shiv.p@example.com")

    def test_invalid_emails(self):
        for email in ["shiv", "shiv@", "@example.com", "shiv@example", "shiv @example.com",
                      "shiv@@example.com", "a" * 65 + "@example.com", "shiv@example.c"]:
            with self.subTest(email=email), self.assertRaisesRegex(AuthError, "valid email"):
                auth.validate_email(email)


class PasswordRuleTests(unittest.TestCase):
    def test_valid_passwords(self):
        for password in ["abcdefg1", "Sunrise2026", "x" * 127 + "1", "Pass word 1"]:
            self.assertEqual(auth.validate_password(password), password)

    def test_invalid_passwords(self):
        cases = {
            "": "choose a password", "abc12": "at least 8", "a" * 128 + "1": "at most 128",
            "abcdefgh": "letter and one number", "12345678a"[:-1] + "9": "letter and one number",
            " Sunrise2026": "start or end with a space", "Sunrise2026 ": "start or end with a space",
            "password123": "too common", "Password1": "too common", "PASSWORD123": "too common",
        }
        for password, message in cases.items():
            with self.subTest(password=password), self.assertRaises(AuthError) as caught:
                auth.validate_password(password)
            self.assertIn(message, str(caught.exception))

    def test_password_cannot_contain_username(self):
        with self.assertRaisesRegex(AuthError, "username"):
            auth.validate_password("shivprasad99", username="ShivPrasad")

    def test_confirmation_must_match(self):
        with self.assertRaisesRegex(AuthError, "don't match"):
            auth.validate_password(GOOD_PASSWORD, confirm=GOOD_PASSWORD + "x")
        self.assertEqual(auth.validate_password(GOOD_PASSWORD, confirm=GOOD_PASSWORD), GOOD_PASSWORD)


class SignUpTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()

    def test_sign_up_creates_user(self):
        user = sign_up(self.db, "Shiv_P", GOOD_PASSWORD, GOOD_PASSWORD, "shiv@example.com")
        self.assertEqual(user.username, "shiv_p")
        self.assertEqual(user.display_name, "Shiv_P")
        self.assertEqual(user.email, "shiv@example.com")
        row = self.db.query_one("SELECT * FROM users WHERE id = ?", (user.id,))
        self.assertEqual(row["username"], "shiv_p")
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertNotIn(GOOD_PASSWORD, row["password_hash"])

    def test_email_is_required(self):
        for email in ["", "   ", None]:
            with self.subTest(email=email), self.assertRaisesRegex(AuthError, "enter your email"):
                real_sign_up(self.db, "shiv", GOOD_PASSWORD, GOOD_PASSWORD, email)

    def test_new_accounts_start_unverified(self):
        user = real_sign_up(self.db, "shiv", GOOD_PASSWORD, email="shiv@example.com")
        self.assertFalse(user.email_verified)
        row = self.db.query_one("SELECT email_verified FROM users WHERE id = ?", (user.id,))
        self.assertEqual(row["email_verified"], 0)

    def test_duplicate_username_is_rejected_case_insensitively(self):
        sign_up(self.db, "shiv", GOOD_PASSWORD)
        for name in ["shiv", "SHIV", " Shiv "]:
            with self.subTest(name=name), self.assertRaisesRegex(AuthError, "already taken"):
                sign_up(self.db, name, GOOD_PASSWORD)

    def test_duplicate_email_is_rejected_case_insensitively(self):
        sign_up(self.db, "shiv", GOOD_PASSWORD, email="shiv@example.com")
        with self.assertRaisesRegex(AuthError, "email already exists"):
            sign_up(self.db, "other", GOOD_PASSWORD, email="SHIV@example.com")

    def test_each_account_needs_its_own_email(self):
        sign_up(self.db, "first", GOOD_PASSWORD, email="same@example.com")
        with self.assertRaisesRegex(AuthError, "email already exists"):
            sign_up(self.db, "second", GOOD_PASSWORD, email="same@example.com")

    def test_invalid_input_creates_nothing(self):
        for args in [("ab", GOOD_PASSWORD), ("shiv", "short1"), ("shiv", GOOD_PASSWORD, "different1")]:
            with self.subTest(args=args), self.assertRaises(AuthError):
                sign_up(self.db, *args)
        self.assertEqual(self.db.query("SELECT id FROM users"), [])


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.user = sign_up(self.db, "Shiv_P", GOOD_PASSWORD, email="shiv@example.com")

    def test_login_with_username(self):
        self.assertEqual(log_in(self.db, "shiv_p", GOOD_PASSWORD).id, self.user.id)

    def test_login_is_case_insensitive_for_username_and_email(self):
        self.assertEqual(log_in(self.db, "  SHIV_P ", GOOD_PASSWORD).id, self.user.id)
        self.assertEqual(log_in(self.db, "Shiv@Example.com", GOOD_PASSWORD).id, self.user.id)

    def test_login_with_email(self):
        self.assertEqual(log_in(self.db, "shiv@example.com", GOOD_PASSWORD).id, self.user.id)

    def test_wrong_password_and_unknown_user_give_the_same_message(self):
        with self.assertRaises(AuthError) as wrong_password:
            log_in(self.db, "shiv_p", "Wrong12345")
        with self.assertRaises(AuthError) as unknown_user:
            log_in(self.db, "nobody", GOOD_PASSWORD)
        with self.assertRaises(AuthError) as unknown_email:
            log_in(self.db, "nobody@example.com", GOOD_PASSWORD)
        self.assertEqual(str(wrong_password.exception), auth.WRONG_LOGIN)
        self.assertEqual(str(unknown_user.exception), auth.WRONG_LOGIN)
        self.assertEqual(str(unknown_email.exception), auth.WRONG_LOGIN)

    def test_password_is_case_sensitive(self):
        with self.assertRaisesRegex(AuthError, "Incorrect"):
            log_in(self.db, "shiv_p", GOOD_PASSWORD.upper())

    def test_empty_fields(self):
        for identifier, password in [("", GOOD_PASSWORD), ("shiv_p", ""), ("", ""), (None, None)]:
            with self.subTest(identifier=identifier), self.assertRaisesRegex(AuthError, "Please enter"):
                log_in(self.db, identifier, password)

    def test_successful_login_records_last_login(self):
        moment = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        log_in(self.db, "shiv_p", GOOD_PASSWORD, now=moment)
        row = self.db.query_one("SELECT last_login FROM users WHERE id = ?", (self.user.id,))
        self.assertEqual(row["last_login"], moment.isoformat(timespec="seconds"))

    def test_account_locks_after_five_wrong_passwords(self):
        now = datetime.now(timezone.utc)
        for _ in range(auth.MAX_FAILED_ATTEMPTS - 1):
            with self.assertRaisesRegex(AuthError, "Incorrect"):
                log_in(self.db, "shiv_p", "Wrong12345", now=now)
        with self.assertRaisesRegex(AuthError, "locked"):
            log_in(self.db, "shiv_p", "Wrong12345", now=now)
        # Even the right password is refused while locked
        with self.assertRaisesRegex(AuthError, "Try again in 15 minutes"):
            log_in(self.db, "shiv_p", GOOD_PASSWORD, now=now)

    def test_lock_expires_after_fifteen_minutes(self):
        now = datetime.now(timezone.utc)
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            with self.assertRaises(AuthError):
                log_in(self.db, "shiv_p", "Wrong12345", now=now)
        with self.assertRaisesRegex(AuthError, "Try again in 1 minute"):
            log_in(self.db, "shiv_p", GOOD_PASSWORD, now=now + timedelta(minutes=14, seconds=30))
        user = log_in(self.db, "shiv_p", GOOD_PASSWORD, now=now + timedelta(minutes=auth.LOCK_MINUTES))
        self.assertEqual(user.id, self.user.id)

    def test_successful_login_resets_failed_attempts(self):
        for _ in range(auth.MAX_FAILED_ATTEMPTS - 1):
            with self.assertRaises(AuthError):
                log_in(self.db, "shiv_p", "Wrong12345")
        log_in(self.db, "shiv_p", GOOD_PASSWORD)
        row = self.db.query_one("SELECT failed_attempts FROM users WHERE id = ?", (self.user.id,))
        self.assertEqual(row["failed_attempts"], 0)
        # A new wrong password starts counting from zero again, so no lock
        with self.assertRaisesRegex(AuthError, "Incorrect"):
            log_in(self.db, "shiv_p", "Wrong12345")

    def test_lockout_is_per_account(self):
        sign_up(self.db, "other", GOOD_PASSWORD)
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            with self.assertRaises(AuthError):
                log_in(self.db, "shiv_p", "Wrong12345")
        self.assertEqual(log_in(self.db, "other", GOOD_PASSWORD).username, "other")

    def test_sql_injection_attempts_fail_safely(self):
        attacks = ["' OR '1'='1", "shiv_p' --", "shiv_p'; DROP TABLE users; --",
                   "\" OR \"\"=\"", "' UNION SELECT * FROM users --", "admin'/*"]
        now = datetime.now(timezone.utc)
        for attack in attacks:
            with self.subTest(attack=attack):
                with self.assertRaises(AuthError):
                    log_in(self.db, attack, "anything1", now=now)
                with self.assertRaises(AuthError):
                    log_in(self.db, "shiv_p", attack, now=now)   # also counts as a wrong password
                with self.assertRaises(AuthError):
                    sign_up(self.db, attack, GOOD_PASSWORD)
        # The table is intact, and once the lock (from the wrong passwords) ends,
        # the real account still works
        self.assertEqual(len(self.db.query("SELECT id FROM users")), 1)
        later = now + timedelta(minutes=auth.LOCK_MINUTES + 1)
        self.assertEqual(log_in(self.db, "shiv_p", GOOD_PASSWORD, now=later).id, self.user.id)

    def test_very_long_input_is_rejected(self):
        with self.assertRaises(AuthError):
            log_in(self.db, "x" * 10_000, "y" * 10_000)


class ChangePasswordTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.user = sign_up(self.db, "shiv", GOOD_PASSWORD)

    def test_change_password(self):
        change_password(self.db, self.user.id, GOOD_PASSWORD, "Moonlight77", "Moonlight77")
        self.assertEqual(log_in(self.db, "shiv", "Moonlight77").id, self.user.id)
        with self.assertRaises(AuthError):
            log_in(self.db, "shiv", GOOD_PASSWORD)

    def test_wrong_current_password(self):
        with self.assertRaisesRegex(AuthError, "current password is incorrect"):
            change_password(self.db, self.user.id, "Wrong12345", "Moonlight77", "Moonlight77")

    def test_new_password_must_differ(self):
        with self.assertRaisesRegex(AuthError, "different"):
            change_password(self.db, self.user.id, GOOD_PASSWORD, GOOD_PASSWORD, GOOD_PASSWORD)

    def test_new_password_must_follow_rules(self):
        for new, message in [("short1", "at least 8"), ("password123", "too common"),
                             ("shiv12345", "username"), ("Moonlight77", "don't match")]:
            with self.subTest(new=new), self.assertRaisesRegex(AuthError, message):
                change_password(self.db, self.user.id, GOOD_PASSWORD, new,
                                "Different99" if message == "don't match" else new)
        self.assertEqual(log_in(self.db, "shiv", GOOD_PASSWORD).id, self.user.id)


class DeleteAccountTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.user = sign_up(self.db, "shiv", GOOD_PASSWORD)
        self.chat = self.db.create_conversation(self.user.id, "Hello")
        self.db.add_message(self.user.id, self.chat, "user", "hi")

    def test_wrong_password_keeps_account(self):
        with self.assertRaisesRegex(AuthError, "Incorrect password"):
            delete_account(self.db, self.user.id, "Wrong12345")
        self.assertEqual(log_in(self.db, "shiv", GOOD_PASSWORD).id, self.user.id)

    def test_delete_removes_user_chats_and_messages(self):
        delete_account(self.db, self.user.id, GOOD_PASSWORD)
        self.assertEqual(self.db.query("SELECT id FROM users"), [])
        self.assertEqual(self.db.query("SELECT id FROM conversations"), [])
        self.assertEqual(self.db.query("SELECT id FROM messages"), [])
        with self.assertRaisesRegex(AuthError, "Incorrect"):
            log_in(self.db, "shiv", GOOD_PASSWORD)

    def test_username_can_be_reused_after_deletion(self):
        delete_account(self.db, self.user.id, GOOD_PASSWORD)
        self.assertEqual(sign_up(self.db, "shiv", GOOD_PASSWORD).username, "shiv")


class ChatHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.alice = sign_up(self.db, "alice", GOOD_PASSWORD)
        self.bob = sign_up(self.db, "bob", GOOD_PASSWORD)

    def test_messages_round_trip(self):
        chat = self.db.create_conversation(self.alice.id, "What is python")
        self.db.add_message(self.alice.id, chat, "user", "what is python")
        self.db.add_message(self.alice.id, chat, "assistant", "Python is a language.", "dataset",
                            {"web_images": [{"thumb": "https://x/y.jpg"}], "question": "what is python"})
        messages = self.db.load_messages(self.alice.id, chat)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["source"], "dataset")
        self.assertEqual(messages[1]["web_images"][0]["thumb"], "https://x/y.jpg")
        self.assertEqual(messages[1]["question"], "what is python")

    def test_conversations_are_listed_newest_first(self):
        first = self.db.create_conversation(self.alice.id, "first")
        second = self.db.create_conversation(self.alice.id, "second")
        self.db.add_message(self.alice.id, first, "user", "bump")  # first is now most recent
        titles = [c["title"] for c in self.db.list_conversations(self.alice.id)]
        self.assertEqual(titles[0], "first")
        self.assertIn("second", titles)
        self.assertEqual(len(titles), 2, second)

    def test_long_titles_are_shortened(self):
        chat = self.db.create_conversation(self.alice.id, "word " * 30)
        title = self.db.list_conversations(self.alice.id)[0]["title"]
        self.assertLessEqual(len(title), 40)
        self.assertTrue(title.endswith("…"), chat)

    def test_users_cannot_see_each_others_chats(self):
        chat = self.db.create_conversation(self.alice.id, "secret")
        self.db.add_message(self.alice.id, chat, "user", "my secret")
        self.assertEqual(self.db.list_conversations(self.bob.id), [])
        self.assertEqual(self.db.load_messages(self.bob.id, chat), [])

    def test_users_cannot_write_to_or_delete_each_others_chats(self):
        chat = self.db.create_conversation(self.alice.id, "secret")
        with self.assertRaises(PermissionError):
            self.db.add_message(self.bob.id, chat, "user", "intruder")
        self.assertFalse(self.db.delete_conversation(self.bob.id, chat))
        self.assertEqual(len(self.db.list_conversations(self.alice.id)), 1)

    def test_delete_conversation(self):
        chat = self.db.create_conversation(self.alice.id, "temp")
        self.db.add_message(self.alice.id, chat, "user", "hello")
        self.assertTrue(self.db.delete_conversation(self.alice.id, chat))
        self.assertEqual(self.db.list_conversations(self.alice.id), [])
        self.assertEqual(self.db.query("SELECT id FROM messages"), [])

    def test_unicode_and_special_characters_are_kept(self):
        chat = self.db.create_conversation(self.alice.id, "हिंदी 🎉")
        text = "Quote ' \" ; -- DROP TABLE users; नमस्ते 🙂"
        self.db.add_message(self.alice.id, chat, "user", text)
        self.assertEqual(self.db.load_messages(self.alice.id, chat)[0]["content"], text)
        self.assertEqual(len(self.db.query("SELECT id FROM users")), 2)


class _PostgresLikeCursor:
    """Behaves like a pg8000 cursor: %s placeholders, RETURNING, no lastrowid."""

    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, params=()):
        if "?" in sql:
            raise AssertionError(f"SQLite-style placeholder sent to Postgres: {sql}")
        self._cursor.execute(sql.replace("%s", "?"), params)

    @property
    def description(self):
        return self._cursor.description

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def close(self):
        self._cursor.close()


class _PostgresLikeConnection:
    def __init__(self):
        self._connection = __import__("sqlite3").connect(":memory:", check_same_thread=False)
        self._connection.execute("PRAGMA foreign_keys = ON")

    def cursor(self):
        connection = self._connection

        class Cursor(_PostgresLikeCursor):
            def execute(self, sql, params=()):
                # SQLite needs this spelling for an auto-increment id
                sql = sql.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
                # Postgres' column catalog -> SQLite's equivalent
                sql = sql.replace("SELECT column_name AS name FROM information_schema.columns "
                                  "WHERE table_name = %s", "SELECT name FROM pragma_table_info(%s)")
                super().execute(sql, params)

        return Cursor(connection.cursor())

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def postgres_like_db():
    """A Database that takes the Postgres code path (without a Postgres server)."""
    original = Database._connect_postgres
    Database._connect_postgres = staticmethod(lambda url: _PostgresLikeConnection())
    try:
        return Database(url="postgresql://user:secret@example.invalid/db")
    finally:
        Database._connect_postgres = original


class PostgresCodePathTests(unittest.TestCase):
    """Run the main flows through the Postgres code path."""

    def setUp(self):
        self.db = postgres_like_db()
        self.assertEqual(self.db.kind, "postgres")

    def test_sign_up_and_log_in(self):
        user = sign_up(self.db, "shiv", GOOD_PASSWORD, email="shiv@example.com")
        self.assertIsInstance(user.id, int)
        self.assertEqual(log_in(self.db, "shiv@example.com", GOOD_PASSWORD).id, user.id)
        with self.assertRaisesRegex(AuthError, "already taken"):
            sign_up(self.db, "SHIV", GOOD_PASSWORD)

    def test_lockout(self):
        sign_up(self.db, "shiv", GOOD_PASSWORD)
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            with self.assertRaises(AuthError):
                log_in(self.db, "shiv", "Wrong12345")
        with self.assertRaisesRegex(AuthError, "Try again"):
            log_in(self.db, "shiv", GOOD_PASSWORD)

    def test_chat_history(self):
        alice = sign_up(self.db, "alice", GOOD_PASSWORD)
        bob = sign_up(self.db, "bob", GOOD_PASSWORD)
        chat = self.db.create_conversation(alice.id, "hello")
        self.db.add_message(alice.id, chat, "user", "hi", extra={"question": "hi"})
        self.assertEqual(self.db.load_messages(alice.id, chat)[0]["question"], "hi")
        self.assertEqual([c["title"] for c in self.db.list_conversations(alice.id)], ["hello"])
        self.assertEqual(self.db.load_messages(bob.id, chat), [])
        self.assertTrue(self.db.delete_conversation(alice.id, chat))

    def test_change_password_and_delete_account(self):
        user = sign_up(self.db, "shiv", GOOD_PASSWORD)
        change_password(self.db, user.id, GOOD_PASSWORD, "Moonlight77", "Moonlight77")
        delete_account(self.db, user.id, "Moonlight77")
        self.assertEqual(self.db.query("SELECT id FROM users"), [])


class _DroppedConnection:
    """A connection the server has closed (Neon does this after a few idle minutes)."""

    def __init__(self):
        self.closed = False

    def cursor(self):
        import pg8000.exceptions

        class Cursor:
            def execute(self, sql, params=()):
                raise pg8000.exceptions.InterfaceError("network error")

            def close(self):
                raise pg8000.exceptions.InterfaceError("network error")

        return Cursor()

    def rollback(self):
        raise pg8000.exceptions.InterfaceError("network error")

    def close(self):
        self.closed = True


class ReconnectTests(unittest.TestCase):
    """A dropped Postgres connection must reconnect instead of crashing the login."""

    def setUp(self):
        self.db = postgres_like_db()
        self.user = sign_up(self.db, "shiv", GOOD_PASSWORD, email="shiv@example.com")
        self.working = self.db._connection
        self.dropped = _DroppedConnection()
        self.db._connection = self.dropped
        self.connects = 0

        def connect(url):
            self.connects += 1
            return self.working

        patcher = unittest.mock.patch.object(Database, "_connect_postgres", staticmethod(connect))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_login_after_the_connection_was_dropped(self):
        self.db.execute("UPDATE users SET email_verified = 1")
        self.db._connection = self.dropped
        self.assertEqual(log_in(self.db, "shiv@example.com", GOOD_PASSWORD).id, self.user.id)
        self.assertEqual(self.connects, 2)  # once for the UPDATE, once for the login
        self.assertTrue(self.dropped.closed)

    def test_query_and_insert_reconnect(self):
        self.assertEqual(len(self.db.query("SELECT id FROM users")), 1)
        self.db._connection = self.dropped
        self.assertIsInstance(self.db.create_conversation(self.user.id, "hi"), int)
        self.assertEqual(self.connects, 2)

    def test_sql_errors_are_not_retried(self):
        self.db._connection = self.working
        with self.assertRaises(Exception):
            self.db.query("SELECT * FROM no_such_table")
        self.assertEqual(self.connects, 0)

    def test_sqlite_never_reconnects(self):
        db = Database(sqlite_path=":memory:")
        self.assertFalse(db._is_connection_lost(OSError("x")))


class PostgresCompatibilityTests(unittest.TestCase):
    def test_placeholders_are_translated_for_postgres(self):
        db = Database.__new__(Database)
        db.kind = "postgres"
        self.assertEqual(db._sql("SELECT * FROM users WHERE id = ? AND name = ?"),
                         "SELECT * FROM users WHERE id = %s AND name = %s")
        db.kind = "sqlite"
        self.assertEqual(db._sql("SELECT ?"), "SELECT ?")

    def test_non_postgres_urls_use_sqlite(self):
        self.assertEqual(Database(url=None, sqlite_path=":memory:").kind, "sqlite")
        self.assertEqual(Database(url="", sqlite_path=":memory:").kind, "sqlite")


if __name__ == "__main__":
    unittest.main(verbosity=1)
