"""Tests for the store module — SQLite draft TTL and CRUD operations."""

import sys, os
import tempfile
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from store import EmailStore


def _make_store():
    """Create a store backed by a temp file."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return EmailStore(db_path=path), path


class TestDraftCRUD:
    def test_save_and_get(self):
        store, _ = _make_store()
        store.save_draft(1, "alice@example.com", "Hi", "Hello there")
        draft = store.get_draft(1)
        assert draft is not None
        assert draft["to_addr"] == "alice@example.com"
        assert draft["subject"] == "Hi"
        assert draft["body"] == "Hello there"

    def test_get_nonexistent(self):
        store, _ = _make_store()
        assert store.get_draft(999) is None

    def test_delete(self):
        store, _ = _make_store()
        store.save_draft(1, "a@b.com", "s", "b")
        store.delete_draft(1)
        assert store.get_draft(1) is None

    def test_overwrite(self):
        store, _ = _make_store()
        store.save_draft(1, "a@b.com", "v1", "body1")
        store.save_draft(1, "a@b.com", "v2", "body2")
        draft = store.get_draft(1)
        assert draft["subject"] == "v2"


class TestDraftTTL:
    def test_fresh_draft_returned(self):
        store, _ = _make_store()
        store.save_draft(1, "a@b.com", "s", "b")
        assert store.get_draft(1, ttl_hours=24) is not None

    def test_expired_draft_returns_none(self):
        store, path = _make_store()
        store.save_draft(1, "a@b.com", "s", "b")
        # Manually backdate the created_at timestamp
        import sqlite3
        old_time = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        conn = sqlite3.connect(path)
        conn.execute("UPDATE pending_drafts SET created_at = ? WHERE chat_id = 1", (old_time,))
        conn.commit()
        conn.close()

        assert store.get_draft(1, ttl_hours=24) is None

    def test_expired_draft_is_deleted(self):
        store, path = _make_store()
        store.save_draft(1, "a@b.com", "s", "b")
        import sqlite3
        old_time = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        conn = sqlite3.connect(path)
        conn.execute("UPDATE pending_drafts SET created_at = ? WHERE chat_id = 1", (old_time,))
        conn.commit()
        conn.close()

        store.get_draft(1, ttl_hours=24)  # triggers deletion
        assert not store.has_draft(1)


class TestSentEmails:
    def test_upsert_and_count(self):
        store, _ = _make_store()
        emails = [
            {"id": "1", "subject": "Hi", "recipient": "a@b.com", "date": "2025-01-01", "body": "hello"},
            {"id": "2", "subject": "Re", "recipient": "c@d.com", "date": "2025-01-02", "body": "world"},
        ]
        store.upsert_sent_emails(emails)
        assert store.count_sent_emails() == 2

    def test_search(self):
        store, _ = _make_store()
        emails = [
            {"id": "1", "subject": "Project update", "recipient": "a@b.com", "date": "2025-01-01", "body": "status report"},
            {"id": "2", "subject": "Lunch plans", "recipient": "c@d.com", "date": "2025-01-02", "body": "pizza"},
        ]
        store.upsert_sent_emails(emails)
        results = store.search_sent_emails(["project"])
        assert len(results) == 1
        assert results[0]["id"] == "1"
