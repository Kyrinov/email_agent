import logging
import sqlite3
import threading
from datetime import datetime, timezone, timedelta

from email_config import EmailAgentConfig

log = logging.getLogger(__name__)


class EmailStore:
    def __init__(self, db_path: str | None = None):
        if db_path is None:
            db_path = EmailAgentConfig().db_path
        self._db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sent_emails (
                    id        TEXT PRIMARY KEY,
                    subject   TEXT,
                    recipient TEXT,
                    date      TEXT,
                    body      TEXT
                );
                CREATE TABLE IF NOT EXISTS pending_drafts (
                    chat_id    INTEGER PRIMARY KEY,
                    to_addr    TEXT,
                    subject    TEXT,
                    body       TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS search_results (
                    chat_id   INTEGER,
                    position  INTEGER,
                    email_id  TEXT,
                    subject   TEXT,
                    sender    TEXT,
                    date      TEXT,
                    snippet   TEXT,
                    PRIMARY KEY (chat_id, position)
                );
                CREATE TABLE IF NOT EXISTS context_email (
                    chat_id   INTEGER PRIMARY KEY,
                    email_id  TEXT,
                    subject   TEXT,
                    sender    TEXT,
                    date      TEXT,
                    body      TEXT
                );
                CREATE TABLE IF NOT EXISTS conversation_context (
                    chat_id     INTEGER PRIMARY KEY,
                    last_action TEXT,
                    summary     TEXT,
                    updated_at  TEXT
                );
            """)

    # --- Sent emails ---

    def upsert_sent_emails(self, emails: list[dict]) -> int:
        with self._lock, self._connect() as conn:
            count = 0
            for e in emails:
                conn.execute(
                    "INSERT OR REPLACE INTO sent_emails (id, subject, recipient, date, body) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (e.get("id"), e.get("subject"), e.get("recipient"), e.get("date"), e.get("body")),
                )
                count += 1
            return count

    def get_sent_emails(self, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sent_emails ORDER BY date DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def search_sent_emails(self, keywords: list[str], limit: int = 8) -> list[dict]:
        if not keywords:
            return self.get_sent_emails(limit)
        conditions = " OR ".join(
            ["subject LIKE ? OR body LIKE ?"] * len(keywords)
        )
        params = []
        for kw in keywords:
            pattern = f"%{kw}%"
            params += [pattern, pattern]
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM sent_emails WHERE {conditions} ORDER BY date DESC LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def count_sent_emails(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM sent_emails").fetchone()[0]

    # --- Pending drafts ---

    def save_draft(self, chat_id: int, to_addr: str, subject: str, body: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO pending_drafts (chat_id, to_addr, subject, body, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (chat_id, to_addr, subject, body, now),
            )

    def get_draft(self, chat_id: int, ttl_hours: int = 24) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_drafts WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            if not row:
                return None
            draft = dict(row)
            created = draft.get("created_at", "")
            if created:
                try:
                    created_dt = datetime.fromisoformat(created)
                    if datetime.now(timezone.utc) - created_dt > timedelta(hours=ttl_hours):
                        log.info("Draft expired for chat_id=%d (created %s)", chat_id, created)
                        self.delete_draft(chat_id)
                        return None
                except ValueError:
                    pass
            return draft

    def delete_draft(self, chat_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM pending_drafts WHERE chat_id = ?", (chat_id,))

    def has_draft(self, chat_id: int) -> bool:
        with self._connect() as conn:
            return conn.execute(
                "SELECT 1 FROM pending_drafts WHERE chat_id = ?", (chat_id,)
            ).fetchone() is not None

    # --- Search results (per chat, for "read N" picking) ---

    def save_search_results(self, chat_id: int, results: list[dict]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM search_results WHERE chat_id = ?", (chat_id,))
            for i, r in enumerate(results, 1):
                conn.execute(
                    "INSERT INTO search_results (chat_id, position, email_id, subject, sender, date, snippet) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (chat_id, i, r.get("id", ""), r.get("subject", ""),
                     r.get("sender", ""), r.get("date", ""), r.get("snippet", "")),
                )

    def get_search_result(self, chat_id: int, position: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM search_results WHERE chat_id = ? AND position = ?",
                (chat_id, position),
            ).fetchone()
            return dict(row) if row else None

    def get_search_results(self, chat_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM search_results WHERE chat_id = ? ORDER BY position",
                (chat_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Context email (last-read email for reply) ---

    def save_context_email(self, chat_id: int, email: dict) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO context_email (chat_id, email_id, subject, sender, date, body) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, email.get("id", ""), email.get("subject", ""),
                 email.get("sender", ""), email.get("date", ""), email.get("body", "")),
            )

    def get_context_email(self, chat_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM context_email WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            return dict(row) if row else None

    # --- Conversation context (for LLM-based intent classification) ---

    def save_conversation_context(self, chat_id: int, last_action: str, summary: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO conversation_context "
                "(chat_id, last_action, summary, updated_at) VALUES (?, ?, ?, ?)",
                (chat_id, last_action, summary, now),
            )

    def get_conversation_context(self, chat_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversation_context WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            return dict(row) if row else None
