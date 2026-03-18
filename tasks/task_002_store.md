---
id: task_002
status: PENDING
priority: HIGH
assigned_to: qwen
created_by: claude
created_at: 2026-03-17
depends_on: task_001 (EmailAgentConfig must exist)
---

# Task 002: SQLite Store

## Context

Building an email agent at `/home/charles/email_agent/`. This module provides local
persistent storage for two things:
1. Cached sent emails (used by the style engine to replicate the user's writing voice)
2. Pending draft state (one draft per Telegram chat session, awaiting user approval before send)

No ORM. Plain `sqlite3` from the standard library only.

## Objective

Implement `store.py` — a thread-safe SQLite wrapper with two tables.

## Files to Create

- `/home/charles/email_agent/store.py`

## Implementation

### Schema

```sql
CREATE TABLE IF NOT EXISTS sent_emails (
    id          TEXT PRIMARY KEY,   -- Gmail message ID
    subject     TEXT,
    recipient   TEXT,               -- To: field
    date        TEXT,               -- ISO8601
    body        TEXT                -- Plain text body
);

CREATE TABLE IF NOT EXISTS pending_drafts (
    chat_id     INTEGER PRIMARY KEY,  -- Telegram chat ID (one draft per user)
    to_addr     TEXT,
    subject     TEXT,
    body        TEXT,
    created_at  TEXT                  -- ISO8601
);
```

### Class: `EmailStore`

```python
class EmailStore:
    def __init__(self, db_path: str = "/home/charles/email_agent/email_agent.db"):
        ...

    # --- Sent emails ---

    def upsert_sent_emails(self, emails: list[dict]) -> int:
        """Insert or replace sent emails. Returns count inserted/updated."""
        # Each dict has keys: id, subject, recipient, date, body

    def get_sent_emails(self, limit: int = 100) -> list[dict]:
        """Return all sent emails ordered by date DESC."""

    def search_sent_emails(self, keywords: list[str], limit: int = 8) -> list[dict]:
        """Return sent emails whose subject or body contain any of the keywords.
        Simple LIKE-based search. Returns up to `limit` results, most recent first."""

    def count_sent_emails(self) -> int:
        """Return total number of stored sent emails."""

    # --- Pending drafts ---

    def save_draft(self, chat_id: int, to_addr: str, subject: str, body: str) -> None:
        """Save or replace the pending draft for this chat session."""

    def get_draft(self, chat_id: int) -> dict | None:
        """Return pending draft for chat_id, or None if none exists."""
        # Returns dict with keys: to_addr, subject, body, created_at

    def delete_draft(self, chat_id: int) -> None:
        """Delete pending draft after send or cancel."""

    def has_draft(self, chat_id: int) -> bool:
        """Return True if a pending draft exists for this chat."""
```

### Thread safety

Use a `threading.Lock` around all write operations. The bot runs in asyncio but
sqlite3 calls happen in executor threads.

### DB path

Accept `db_path` as constructor arg. Default to `/home/charles/email_agent/email_agent.db`.
Create the database and tables on `__init__` if they don't exist.

## Acceptance Criteria

```python
from store import EmailStore

store = EmailStore()

# Test sent emails
store.upsert_sent_emails([
    {"id": "abc123", "subject": "Meeting tomorrow", "recipient": "john@example.com",
     "date": "2026-03-01T10:00:00", "body": "Hi John, just confirming..."},
    {"id": "def456", "subject": "Project update", "recipient": "sarah@example.com",
     "date": "2026-03-05T14:00:00", "body": "Hi Sarah, quick update on..."},
])
assert store.count_sent_emails() == 2
results = store.search_sent_emails(["meeting"])
assert len(results) == 1 and results[0]["subject"] == "Meeting tomorrow"

# Test draft
store.save_draft(12345, "bob@example.com", "Hello", "Dear Bob,\n\nJust writing to say...")
assert store.has_draft(12345)
draft = store.get_draft(12345)
assert draft["to_addr"] == "bob@example.com"
store.delete_draft(12345)
assert not store.has_draft(12345)

print("All assertions passed.")
```

## Completion Report
<!-- qwen fills this in when done -->
_Status: Not started_
