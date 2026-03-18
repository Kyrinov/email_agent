"""Tests for the guardrails module — email validation, error sanitization, rate limiting."""

import time
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from guardrails import validate_email_address, sanitize_error, RateLimiter


# --- Email validation ---

class TestEmailValidation:
    def test_valid_addresses(self):
        assert validate_email_address("alice@example.com") == "alice@example.com"
        assert validate_email_address("bob.smith@company.co.uk") == "bob.smith@company.co.uk"
        assert validate_email_address("user+tag@gmail.com") == "user+tag@gmail.com"
        assert validate_email_address("test@sub.domain.org") == "test@sub.domain.org"

    def test_strips_whitespace(self):
        assert validate_email_address("  alice@example.com  ") == "alice@example.com"

    def test_rejects_empty(self):
        assert validate_email_address("") is None
        assert validate_email_address("   ") is None

    def test_rejects_missing_at(self):
        assert validate_email_address("aliceexample.com") is None

    def test_rejects_missing_domain(self):
        assert validate_email_address("alice@") is None
        assert validate_email_address("alice@.com") is None

    def test_rejects_missing_tld(self):
        assert validate_email_address("alice@example") is None

    def test_rejects_spaces_in_address(self):
        assert validate_email_address("alice @example.com") is None
        assert validate_email_address("alice@ example.com") is None

    def test_rejects_multiple_at(self):
        assert validate_email_address("alice@@example.com") is None

    def test_rejects_injection_attempts(self):
        assert validate_email_address("alice@example.com\nBCC: evil@hacker.com") is None
        assert validate_email_address("alice@example.com, evil@hacker.com") is None
        assert validate_email_address("<script>@example.com") is None


# --- Error sanitization ---

class TestSanitizeError:
    def test_short_safe_message_passes_through(self):
        msg = sanitize_error(ValueError("Invalid email format"))
        assert msg == "Invalid email format"

    def test_hides_api_related_errors(self):
        msg = sanitize_error(RuntimeError("Invalid API key: sk-1234..."))
        assert "sk-1234" not in msg
        assert "service error" in msg.lower()

    def test_hides_token_errors(self):
        msg = sanitize_error(RuntimeError("Token refresh failed at /home/user/.creds"))
        assert "/home/user" not in msg
        assert "service error" in msg.lower()

    def test_hides_credential_errors(self):
        msg = sanitize_error(RuntimeError("Credential file not found at /secret/path"))
        assert "/secret/path" not in msg

    def test_truncates_long_errors(self):
        msg = sanitize_error(RuntimeError("x" * 300))
        assert len(msg) < 300


# --- Rate limiter ---

class TestRateLimiter:
    def test_allows_under_limit(self):
        limiter = RateLimiter(max_requests=5, window_seconds=60)
        for _ in range(5):
            assert limiter.check(chat_id=1) is True

    def test_blocks_over_limit(self):
        limiter = RateLimiter(max_requests=3, window_seconds=60)
        for _ in range(3):
            assert limiter.check(chat_id=1) is True
        assert limiter.check(chat_id=1) is False

    def test_separate_chat_ids(self):
        limiter = RateLimiter(max_requests=2, window_seconds=60)
        assert limiter.check(chat_id=1) is True
        assert limiter.check(chat_id=1) is True
        assert limiter.check(chat_id=1) is False
        # Different chat_id should still be allowed
        assert limiter.check(chat_id=2) is True

    def test_window_expiry(self):
        limiter = RateLimiter(max_requests=1, window_seconds=1)
        assert limiter.check(chat_id=1) is True
        assert limiter.check(chat_id=1) is False
        time.sleep(1.1)
        assert limiter.check(chat_id=1) is True
