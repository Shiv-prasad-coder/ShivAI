"""Sign up, log in, change password and delete accounts.

Passwords are never stored: only a salted PBKDF2-SHA256 hash
("pbkdf2_sha256$<iterations>$<salt>$<hash>"). Five wrong passwords lock an
account for 15 minutes. Login errors never reveal whether a username exists.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from model.database import now_iso

ITERATIONS = 200_000
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 15

USERNAME_RULE = re.compile(r"^[a-z][a-z0-9_]{2,19}$")
EMAIL_RULE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)
RESERVED_USERNAMES = {"admin", "administrator", "root", "shivai", "guest", "system",
                      "support", "moderator", "null", "none", "user", "test"}
COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890",
    "qwerty123", "qwertyuiop", "iloveyou", "11111111", "abc12345", "abcd1234",
    "admin123", "welcome1", "welcome123", "letmein1", "passw0rd", "india123",
    "shivai123", "football1", "monkey123", "dragon123", "sunshine1", "princess1",
}
WRONG_LOGIN = "Incorrect username/email or password."


class AuthError(ValueError):
    """A sign-up or login problem, with a message safe to show the user."""


@dataclass
class User:
    id: int
    username: str
    display_name: str
    email: str | None


# ------------------------------------------------------------- passwords --

def hash_password(password, salt=None, iterations=ITERATIONS):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password, stored):
    try:
        algorithm, iterations, salt, expected = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    candidate = hash_password(password, salt, int(iterations)).split("$")[3]
    return hmac.compare_digest(candidate, expected)


# Used to spend the same time on unknown usernames as on real ones
_DUMMY_HASH = hash_password(secrets.token_hex(8))


# ------------------------------------------------------------ validation --

def validate_username(username):
    name = (username or "").strip()
    if not name:
        raise AuthError("Please choose a username.")
    if len(name) < 3 or len(name) > 20:
        raise AuthError("Username must be 3–20 characters long.")
    if not USERNAME_RULE.match(name.lower()):
        raise AuthError("Username must start with a letter and use only letters, numbers and _.")
    if name.lower() in RESERVED_USERNAMES:
        raise AuthError("That username is reserved. Please choose another.")
    return name


def validate_email(email):
    email = (email or "").strip()
    if not email:
        return None  # email is optional
    if len(email) > 254 or not EMAIL_RULE.match(email):
        raise AuthError("Please enter a valid email address, like name@example.com.")
    return email.lower()


def validate_password(password, username="", confirm=None):
    if password is None or password == "":
        raise AuthError("Please choose a password.")
    if len(password) < 8:
        raise AuthError("Password must be at least 8 characters long.")
    if len(password) > 128:
        raise AuthError("Password must be at most 128 characters long.")
    if password != password.strip():
        raise AuthError("Password can't start or end with a space.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise AuthError("Password must contain at least one letter and one number.")
    if password.lower() in COMMON_PASSWORDS:
        raise AuthError("That password is too common. Please choose a stronger one.")
    if username and username.lower() in password.lower():
        raise AuthError("Password can't contain your username.")
    if confirm is not None and password != confirm:
        raise AuthError("The two passwords don't match.")
    return password


# -------------------------------------------------------------- accounts --

def _user(row):
    return User(id=row["id"], username=row["username"], display_name=row["display_name"],
                email=row["email"])


def sign_up(db, username, password, confirm=None, email=None):
    """Create an account. Returns the new User or raises AuthError."""
    display_name = validate_username(username)
    username = display_name.lower()
    email = validate_email(email)
    validate_password(password, username, confirm)

    if db.query_one("SELECT id FROM users WHERE username = ?", (username,)):
        raise AuthError("That username is already taken.")
    if email and db.query_one("SELECT id FROM users WHERE email = ?", (email,)):
        raise AuthError("An account with that email already exists. Try logging in.")

    try:
        user_id = db.execute(
            "INSERT INTO users (username, display_name, email, password_hash, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (username, display_name, email, hash_password(password), now_iso()))
    except Exception as error:  # race: someone took it a moment ago
        if "unique" in str(error).lower():
            raise AuthError("That username or email is already taken.") from error
        raise
    return User(id=user_id, username=username, display_name=display_name, email=email)


def log_in(db, identifier, password, now=None):
    """Log in with username or email. Returns the User or raises AuthError."""
    now = now or datetime.now(timezone.utc)
    identifier = (identifier or "").strip().lower()
    if not identifier or not password:
        raise AuthError("Please enter your username (or email) and password.")

    column = "email" if "@" in identifier else "username"
    row = db.query_one(f"SELECT * FROM users WHERE {column} = ?", (identifier,))

    if row is None:
        verify_password(password, _DUMMY_HASH)  # same timing as a real account
        raise AuthError(WRONG_LOGIN)

    if row["locked_until"]:
        locked_until = datetime.fromisoformat(row["locked_until"])
        if now < locked_until:
            minutes = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(f"Too many wrong passwords. Try again in {minutes} minute"
                            f"{'s' if minutes != 1 else ''}.")

    if not verify_password(password, row["password_hash"]):
        attempts = (row["failed_attempts"] or 0) + 1
        locked_until = None
        if attempts >= MAX_FAILED_ATTEMPTS:
            locked_until = (now + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds")
            attempts = 0
        db.execute("UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                   (attempts, locked_until, row["id"]))
        if locked_until:
            raise AuthError(f"Too many wrong passwords. Your account is locked for "
                            f"{LOCK_MINUTES} minutes.")
        raise AuthError(WRONG_LOGIN)

    db.execute("UPDATE users SET failed_attempts = 0, locked_until = NULL, last_login = ? "
               "WHERE id = ?", (now.isoformat(timespec="seconds"), row["id"]))
    return _user(row)


def change_password(db, user_id, current_password, new_password, confirm=None):
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if row is None:
        raise AuthError("Account not found.")
    if not verify_password(current_password or "", row["password_hash"]):
        raise AuthError("Your current password is incorrect.")
    validate_password(new_password, row["username"], confirm)
    if verify_password(new_password, row["password_hash"]):
        raise AuthError("The new password must be different from the current one.")
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (hash_password(new_password), user_id))


def delete_account(db, user_id, password):
    """Delete the account and all its chats (password required)."""
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if row is None:
        raise AuthError("Account not found.")
    if not verify_password(password or "", row["password_hash"]):
        raise AuthError("Incorrect password.")
    conversations = db.query("SELECT id FROM conversations WHERE user_id = ?", (user_id,))
    for conversation in conversations:
        db.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation["id"],))
    db.execute("DELETE FROM conversations WHERE user_id = ?", (user_id,))
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
