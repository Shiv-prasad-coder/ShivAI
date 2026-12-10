"""Storage for user accounts and chat history.

- On your PC: a SQLite file (data/shivai.db), no setup needed.
- Online: Postgres, when DATABASE_URL is set (Streamlit secrets or environment),
  e.g. a free Neon or Supabase database:
      DATABASE_URL = "postgresql://user:password@host/dbname?sslmode=require"

SQL is written once with "?" placeholders and adapted for Postgres.
"""

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

DEFAULT_SQLITE_PATH = Path("data/shivai.db")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id {id_type},
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        email TEXT UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_login TEXT,
        failed_attempts INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT,
        email_verified INTEGER NOT NULL DEFAULT 0,
        logins_ended_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS email_codes (
        id {id_type},
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        purpose TEXT NOT NULL,
        code_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        used_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_email_codes_user ON email_codes(user_id, purpose, id)",
    # "Remember me" logins: only a hash of the browser's session key is stored
    """CREATE TABLE IF NOT EXISTS sessions (
        id {id_type},
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_used TEXT
    )""",
    # Questions ShivAI couldn't answer well (no user id: only the question is kept)
    """CREATE TABLE IF NOT EXISTS question_log (
        id {id_type},
        question TEXT NOT NULL,
        normalized TEXT NOT NULL,
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL,
        resolved INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_question_log_open ON question_log(resolved, normalized)",
    # Answers added from the admin panel (kept in the database, so they survive restarts)
    """CREATE TABLE IF NOT EXISTS knowledge (
        id {id_type},
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        added_by TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS conversations (
        id {id_type},
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id {id_type},
        conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        source TEXT,
        extra TEXT,
        created_at TEXT NOT NULL
    )""",
    # 👍/👎 ratings of answers (no user id: only the question and answer are kept)
    """CREATE TABLE IF NOT EXISTS feedback (
        id {id_type},
        question TEXT,
        answer TEXT NOT NULL,
        source TEXT,
        rating TEXT NOT NULL,
        suggestion TEXT,
        created_at TEXT NOT NULL
    )""",
    # Small app-wide values that must survive restarts (e.g. the AI model's health)
    """CREATE TABLE IF NOT EXISTS app_state (
        id {id_type},
        name TEXT NOT NULL UNIQUE,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations(user_id, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id)",
]


def _close_quietly(thing):
    """Close a cursor or connection, ignoring errors (it may already be broken)."""
    try:
        thing.close()
    except Exception:
        pass


def now_iso():
    # Microseconds, so two messages in the same second still sort correctly
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Database:
    """Tiny wrapper so the same code runs on SQLite and Postgres."""

    def __init__(self, url=None, sqlite_path=None):
        self.url = url
        self._lock = threading.Lock()

        if url and url.startswith(("postgres://", "postgresql://")):
            self.kind = "postgres"
            self._connection = self._connect_postgres(url)
            id_type = "SERIAL PRIMARY KEY"
        else:
            self.kind = "sqlite"
            path = Path(sqlite_path or DEFAULT_SQLITE_PATH)
            if str(path) != ":memory:":
                path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = sqlite3.connect(str(path), check_same_thread=False)
            self._connection.execute("PRAGMA foreign_keys = ON")
            id_type = "INTEGER PRIMARY KEY AUTOINCREMENT"

        # Upgrade databases created before a column existed (CREATE TABLE IF NOT
        # EXISTS doesn't add new columns to an existing table)
        for statement in SCHEMA[:1]:
            self.execute(statement.format(id_type=id_type))
        self._ensure_column("users", "email_verified", "INTEGER NOT NULL DEFAULT 0")
        self._ensure_column("users", "logins_ended_at", "TEXT")
        for statement in SCHEMA[1:]:
            self.execute(statement.format(id_type=id_type))

    def _ensure_column(self, table, column, definition):
        if self.kind == "postgres":
            rows = self.query("SELECT column_name AS name FROM information_schema.columns "
                              "WHERE table_name = ?", (table,))
        else:
            rows = self.query(f"PRAGMA table_info({table})")
        if column not in {row["name"] for row in rows}:
            self.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    @staticmethod
    def _connect_postgres(url):
        import ssl

        import pg8000.dbapi  # pure Python driver

        parts = urlparse(url)
        options = parse_qs(parts.query)
        ssl_mode = options.get("sslmode", ["require"])[0]
        context = None
        if ssl_mode != "disable":
            context = ssl.create_default_context()
        return pg8000.dbapi.connect(
            user=unquote(parts.username or ""), password=unquote(parts.password or ""),
            host=parts.hostname, port=parts.port or 5432,
            database=(parts.path or "/postgres").lstrip("/"), ssl_context=context,
        )

    def _sql(self, sql):
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    def _is_connection_lost(self, error):
        """True when the Postgres server closed our connection (Neon does this
        after a few idle minutes), as opposed to an error in the SQL itself."""
        if self.kind != "postgres":
            return False
        import pg8000.exceptions

        return isinstance(error, (pg8000.exceptions.InterfaceError, OSError, EOFError))

    def _reconnect(self):
        _close_quietly(self._connection)
        self._connection = self._connect_postgres(self.url)

    def _with_retry(self, run):
        """Run run(), reconnecting and trying once more if the connection was lost."""
        with self._lock:
            try:
                return run()
            except Exception as error:
                if not self._is_connection_lost(error):
                    raise
                self._reconnect()
                return run()

    def execute(self, sql, params=()):
        """Run a statement; returns the new row id for INSERTs."""
        return self._with_retry(lambda: self._execute(sql, params))

    def query(self, sql, params=()):
        """Return rows as dicts."""
        return self._with_retry(lambda: self._query(sql, params))

    def _execute(self, sql, params):
        cursor = self._connection.cursor()
        try:
            if self.kind == "postgres" and sql.lstrip().upper().startswith("INSERT"):
                cursor.execute(self._sql(sql) + " RETURNING id", params)
                row_id = cursor.fetchone()[0]
            else:
                cursor.execute(self._sql(sql), params)
                # Postgres cursors (pg8000) have no lastrowid
                row_id = getattr(cursor, "lastrowid", None)
            self._connection.commit()
            return row_id
        except Exception:
            try:
                self._connection.rollback()
            except Exception:
                pass  # the connection may already be gone
            raise
        finally:
            _close_quietly(cursor)

    def _query(self, sql, params):
        cursor = self._connection.cursor()
        try:
            cursor.execute(self._sql(sql), params)
            columns = [c[0] for c in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            if self.kind == "postgres":
                self._connection.commit()
            return rows
        except Exception:
            # A failed read leaves Postgres in "transaction aborted": undo it, or
            # every later query on this shared connection fails for everyone
            try:
                self._connection.rollback()
            except Exception:
                pass  # the connection may already be gone
            raise
        finally:
            _close_quietly(cursor)

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ----- chat history -------------------------------------------------

    def create_conversation(self, user_id, title):
        stamp = now_iso()
        return self.execute(
            "INSERT INTO conversations (user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (user_id, _title(title), stamp, stamp))

    def add_message(self, user_id, conversation_id, role, content, source=None, extra=None):
        """Save a message. Refuses conversations that belong to someone else."""
        if not self.owns_conversation(user_id, conversation_id):
            raise PermissionError("This conversation belongs to another user.")
        stamp = now_iso()
        self.execute(
            "INSERT INTO messages (conversation_id, role, content, source, extra, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (conversation_id, role, content or "", source,
             json.dumps(extra) if extra else None, stamp))
        self.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (stamp, conversation_id))

    def owns_conversation(self, user_id, conversation_id):
        return self.query_one("SELECT id FROM conversations WHERE id = ? AND user_id = ?",
                              (conversation_id, user_id)) is not None

    def list_conversations(self, user_id, limit=30):
        # Newest activity first. Message ids always increase, unlike timestamps,
        # which can be equal for two quick messages.
        return self.query(
            "SELECT c.id, c.title, c.updated_at, "
            "COALESCE((SELECT MAX(m.id) FROM messages m WHERE m.conversation_id = c.id), 0) "
            "AS last_message FROM conversations c WHERE c.user_id = ? "
            "ORDER BY last_message DESC, c.id DESC LIMIT ?", (user_id, limit))

    def load_messages(self, user_id, conversation_id):
        """Messages of one of the user's conversations ([] for anyone else's)."""
        if not self.owns_conversation(user_id, conversation_id):
            return []
        rows = self.query(
            "SELECT role, content, source, extra FROM messages WHERE conversation_id = ? ORDER BY id",
            (conversation_id,))
        messages = []
        for row in rows:
            message = {"role": row["role"], "content": row["content"], "source": row["source"]}
            if row["extra"]:
                message.update(json.loads(row["extra"]))
            messages.append(message)
        return messages

    # ----- app-wide values ---------------------------------------------

    def get_state(self, name, default=None):
        """A JSON value saved with set_state, or default."""
        row = self.query_one("SELECT value FROM app_state WHERE name = ?", (name,))
        return json.loads(row["value"]) if row else default

    def set_state(self, name, value):
        text, stamp = json.dumps(value), now_iso()
        if self.query_one("SELECT id FROM app_state WHERE name = ?", (name,)):
            self.execute("UPDATE app_state SET value = ?, updated_at = ? WHERE name = ?", (text, stamp, name))
        else:
            self.execute("INSERT INTO app_state (name, value, updated_at) VALUES (?, ?, ?)",
                         (name, text, stamp))

    def delete_conversation(self, user_id, conversation_id):
        if not self.owns_conversation(user_id, conversation_id):
            return False
        self.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
        self.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return True


def _title(text):
    text = " ".join((text or "New chat").split())
    return text if len(text) <= 40 else text[:39].rstrip() + "…"


_shared = None
_shared_lock = threading.Lock()


def get_database():
    """The app's shared database (Postgres if DATABASE_URL is set, else SQLite)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            url = os.environ.get("DATABASE_URL")
            if not url:
                try:
                    import streamlit as st
                    url = st.secrets.get("DATABASE_URL")
                except Exception:
                    url = None
            # SHIVAI_DB_PATH lets tests use a throwaway SQLite file
            _shared = Database(url, sqlite_path=os.environ.get("SHIVAI_DB_PATH"))
        return _shared
