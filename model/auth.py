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


CODE_MINUTES = 10              # codes expire after this long
CODE_MAX_ATTEMPTS = 5          # wrong guesses allowed per code
CODE_COOLDOWN_SECONDS = 60     # wait between "send me a code" requests
CODES_PER_HOUR = 5             # max codes sent to one account per hour
BAD_CODE = "That code is incorrect or has expired. Check the email or request a new code."
RESET_SENT = ("If an account with that username or email exists, we've sent a 6-digit "
              "code to its email address.")


class AuthError(ValueError):
    """A sign-up or login problem, with a message safe to show the user."""


@dataclass
class User:
    id: int
    username: str
    display_name: str
    email: str | None
    email_verified: bool = False


class EmailNotVerified(AuthError):
    """Correct password, but the email address hasn't been verified yet."""

    def __init__(self, user):
        super().__init__("Please verify your email address to continue.")
        self.user = user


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


def validate_email(email, required=False):
    email = (email or "").strip()
    if not email:
        if required:
            raise AuthError("Please enter your email address. We'll send you a code to verify it.")
        return None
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
                email=row["email"], email_verified=bool(row.get("email_verified")))


def sign_up(db, username, password, confirm=None, email=None):
    """Create an account (email not yet verified). Returns the new User or raises
    AuthError. Send the verification code with send_code(..., "verify")."""
    display_name = validate_username(username)
    username = display_name.lower()
    email = validate_email(email, required=True)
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
    user = _user(row)
    if not user.email_verified:
        raise EmailNotVerified(user)  # password was right; only verification is missing
    return user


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
    end_all_sessions(db, user_id)  # other devices must log in with the new password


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
    db.execute("DELETE FROM email_codes WHERE user_id = ?", (user_id,))
    end_all_sessions(db, user_id)
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))


# ----------------------------------------------------------- email codes --

def _code_hash(user_id, purpose, code):
    return hashlib.sha256(f"{user_id}:{purpose}:{code}".encode("utf-8")).hexdigest()


def _clean_code(code):
    return re.sub(r"[\s-]", "", code or "")


def _now(now):
    return now or datetime.now(timezone.utc)


def _iso(moment):
    """One fixed format, so stored times compare correctly as text."""
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


def send_code(db, mailer, user_id, purpose, now=None):
    """Email a new 6-digit code ("verify" or "reset"). Older codes for the same
    purpose stop working. Raises AuthError if requested too often."""
    from model.mailer import code_email

    now = _now(now)
    row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
    if row is None or not row["email"]:
        raise AuthError("This account has no email address.")

    recent = db.query("SELECT created_at, purpose FROM email_codes WHERE user_id = ? "
                      "AND created_at > ? ORDER BY id DESC", (user_id, _iso(now - timedelta(hours=1))))
    # The wait applies per kind of code (verifying and then resetting right away
    # is fine); the hourly limit counts all codes.
    same_kind = [r for r in recent if r["purpose"] == purpose]
    if same_kind:
        waited = (now - datetime.fromisoformat(same_kind[0]["created_at"])).total_seconds()
        if waited < CODE_COOLDOWN_SECONDS:
            seconds = int(CODE_COOLDOWN_SECONDS - waited) + 1
            raise AuthError(f"Please wait {seconds} seconds before requesting another code.")
    if len(recent) >= CODES_PER_HOUR:
        raise AuthError("Too many codes requested. Please try again in an hour.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("UPDATE email_codes SET used_at = ? WHERE user_id = ? AND purpose = ? AND used_at IS NULL",
               (_iso(now), user_id, purpose))
    db.execute("INSERT INTO email_codes (user_id, purpose, code_hash, created_at, expires_at) "
               "VALUES (?, ?, ?, ?, ?)",
               (user_id, purpose, _code_hash(user_id, purpose, code), _iso(now),
                _iso(now + timedelta(minutes=CODE_MINUTES))))

    subject, text, html = code_email(code, purpose, CODE_MINUTES)
    mailer.send(row["email"], subject, text, html)
    return code if getattr(mailer, "dev_mode", False) else None


def _use_code(db, user_id, purpose, code, now):
    """Check a code; marks it used on success. Raises AuthError(BAD_CODE) otherwise."""
    code = _clean_code(code)
    entry = db.query_one("SELECT * FROM email_codes WHERE user_id = ? AND purpose = ? "
                         "AND used_at IS NULL ORDER BY id DESC LIMIT 1", (user_id, purpose))
    if entry is None or now >= datetime.fromisoformat(entry["expires_at"]):
        raise AuthError(BAD_CODE)
    if entry["attempts"] >= CODE_MAX_ATTEMPTS:
        raise AuthError("Too many wrong codes. Please request a new code.")
    if not re.fullmatch(r"\d{6}", code) or not hmac.compare_digest(
            entry["code_hash"], _code_hash(user_id, purpose, code)):
        attempts = entry["attempts"] + 1
        db.execute("UPDATE email_codes SET attempts = ? WHERE id = ?", (attempts, entry["id"]))
        if attempts >= CODE_MAX_ATTEMPTS:
            raise AuthError("Too many wrong codes. Please request a new code.")
        raise AuthError(BAD_CODE)
    db.execute("UPDATE email_codes SET used_at = ? WHERE id = ?", (_iso(now), entry["id"]))


def verify_email(db, user_id, code, now=None):
    """Confirm the emailed code. Returns the (now verified) User."""
    now = _now(now)
    _use_code(db, user_id, "verify", code, now)
    db.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))
    return _user(db.query_one("SELECT * FROM users WHERE id = ?", (user_id,)))


def set_email(db, user_id, email):
    """Add or change the email of an unverified account (e.g. older accounts
    created when email was optional). The new address must then be verified."""
    email = validate_email(email, required=True)
    other = db.query_one("SELECT id FROM users WHERE email = ? AND id <> ?", (email, user_id))
    if other:
        raise AuthError("An account with that email already exists.")
    db.execute("UPDATE users SET email = ?, email_verified = 0 WHERE id = ?", (email, user_id))
    db.execute("UPDATE email_codes SET used_at = ? WHERE user_id = ? AND purpose = 'verify' "
               "AND used_at IS NULL", (now_iso(), user_id))
    return email


def _find_account(db, identifier):
    identifier = (identifier or "").strip().lower()
    if not identifier:
        return None
    column = "email" if "@" in identifier else "username"
    return db.query_one(f"SELECT * FROM users WHERE {column} = ?", (identifier,))


def request_password_reset(db, mailer, identifier, now=None):
    """Email a reset code if the account exists. Always returns RESET_SENT, so
    the answer never reveals whether an account exists."""
    if not (identifier or "").strip():
        raise AuthError("Please enter your username or email.")
    row = _find_account(db, identifier)
    if row and row["email"]:
        try:
            send_code(db, mailer, row["id"], "reset", now)
        except AuthError:
            pass  # too many requests: stay silent rather than reveal the account
    return RESET_SENT


def reset_password(db, identifier, code, new_password, confirm=None, now=None):
    """Set a new password using an emailed reset code. Returns the User."""
    now = _now(now)
    row = _find_account(db, identifier)
    if row is None:
        raise AuthError(BAD_CODE)
    # Check the new password first, so a typo there doesn't use up code attempts
    validate_password(new_password, row["username"], confirm)
    _use_code(db, row["id"], "reset", code, now)
    db.execute("UPDATE users SET password_hash = ?, failed_attempts = 0, locked_until = NULL, "
               "email_verified = 1 WHERE id = ?", (hash_password(new_password), row["id"]))
    end_all_sessions(db, row["id"])  # someone may have had the old password
    db.execute("UPDATE email_codes SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
               (_iso(now), row["id"]))
    return _user(db.query_one("SELECT * FROM users WHERE id = ?", (row["id"],)))


# ------------------------------------------------------- "remember me" sessions --

SESSION_DAYS = 30


def _token_hash(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def create_session(db, user_id, now=None, days=SESSION_DAYS):
    """Start a remembered login. Returns the secret key to store in the browser."""
    now = _now(now)
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions (user_id, token_hash, created_at, expires_at, last_used) "
               "VALUES (?, ?, ?, ?, ?)",
               (user_id, _token_hash(token), _iso(now), _iso(now + timedelta(days=days)), _iso(now)))
    return token


def user_from_session(db, token, now=None):
    """The User a browser's session key belongs to, or None (unknown, expired,
    or the email isn't verified)."""
    if not isinstance(token, str) or not token or len(token) > 200:
        return None
    now = _now(now)
    session = db.query_one("SELECT * FROM sessions WHERE token_hash = ?", (_token_hash(token),))
    if session is None:
        return None
    if now >= datetime.fromisoformat(session["expires_at"]):
        db.execute("DELETE FROM sessions WHERE id = ?", (session["id"],))
        return None
    row = db.query_one("SELECT * FROM users WHERE id = ?", (session["user_id"],))
    if row is None or not row["email_verified"]:
        return None
    db.execute("UPDATE sessions SET last_used = ? WHERE id = ?", (_iso(now), session["id"]))
    return _user(row)


def end_session(db, token):
    """Log out this browser."""
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def end_all_sessions(db, user_id, now=None):
    """Log out every device of this account: remembered logins, and (through
    still_logged_in) tabs that are open right now."""
    db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    db.execute("UPDATE users SET logins_ended_at = ? WHERE id = ?", (_iso(_now(now)), user_id))


def still_logged_in(db, user_id, logged_in_at):
    """False if the account was deleted, or all its logins were ended (log out
    everywhere, password changed or reset) after this tab logged in."""
    row = db.query_one("SELECT logins_ended_at FROM users WHERE id = ?", (user_id,))
    if row is None:
        return False
    ended = row["logins_ended_at"]
    return not (ended and logged_in_at and datetime.fromisoformat(ended) > logged_in_at)
