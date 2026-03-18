"""Tests for the composer module — JSON extraction and draft validation."""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from composer import _extract_json, _validate_draft


class TestExtractJson:
    def test_plain_json(self):
        result = _extract_json('{"to": "a@b.com", "subject": "Hi", "body": "Hello"}')
        assert result["to"] == "a@b.com"

    def test_fenced_json(self):
        text = '```json\n{"to": "a@b.com", "subject": "Hi", "body": "Hello"}\n```'
        result = _extract_json(text)
        assert result["to"] == "a@b.com"

    def test_whitespace_padding(self):
        text = '  \n  {"to": "x@y.com", "subject": "s", "body": "b"}  \n  '
        result = _extract_json(text)
        assert result["to"] == "x@y.com"


class TestValidateDraft:
    def test_valid_draft_passes(self):
        draft = {"to": "alice@example.com", "subject": "Hello", "body": "Hi there"}
        result = _validate_draft(draft)
        assert result["to"] == "alice@example.com"
        assert result["subject"] == "Hello"
        assert result["body"] == "Hi there"

    def test_invalid_email_cleared(self):
        draft = {"to": "not-an-email", "subject": "Hi", "body": "Hello"}
        result = _validate_draft(draft)
        assert result["to"] == ""

    def test_empty_email_stays_empty(self):
        draft = {"to": "", "subject": "Hi", "body": "Hello"}
        result = _validate_draft(draft)
        assert result["to"] == ""

    def test_subject_truncated(self):
        draft = {"to": "a@b.com", "subject": "x" * 500, "body": "Hi"}
        result = _validate_draft(draft)
        assert len(result["subject"]) == 200

    def test_body_truncated(self):
        draft = {"to": "a@b.com", "subject": "Hi", "body": "x" * 60000}
        result = _validate_draft(draft)
        assert len(result["body"]) == 50000

    def test_missing_fields_default_empty(self):
        draft = {}
        result = _validate_draft(draft)
        assert result["to"] == ""
        assert result["subject"] == ""
        assert result["body"] == ""

    def test_injection_in_email_rejected(self):
        draft = {"to": "a@b.com\nBCC: evil@hacker.com", "subject": "Hi", "body": "Hello"}
        result = _validate_draft(draft)
        assert result["to"] == ""
