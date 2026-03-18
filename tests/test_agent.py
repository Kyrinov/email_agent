"""Tests for the agent module — intent detection, input validation, rate limiting."""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent import _intent


class TestIntentDetection:
    def test_inbox_keywords(self):
        assert _intent("check my inbox") == "inbox"
        assert _intent("any new emails?") == "inbox"
        assert _intent("check mail") == "inbox"

    def test_compose_keywords(self):
        assert _intent("compose an email to Bob") == "compose"
        assert _intent("draft a message to alice@example.com") == "compose"
        assert _intent("write an email about the project") == "compose"
        assert _intent("send an email to John") == "compose"

    def test_search_keywords(self):
        assert _intent("search for invoices") == "search"
        assert _intent("find the invoice") == "search"
        assert _intent("show me the report") == "search"
        # Note: "from", "emails", "mail" are also inbox keywords and
        # inbox is checked before search, so avoid those in search prompts

    def test_sync_keywords(self):
        assert _intent("sync my style") == "sync"
        assert _intent("resync sent mail") == "sync"
        assert _intent("refresh style data") == "sync"

    def test_defaults_to_inbox(self):
        assert _intent("hello") == "inbox"
        assert _intent("what's up") == "inbox"

    def test_sync_takes_priority(self):
        # "sync" should match before other intents
        assert _intent("sync emails from inbox") == "sync"
