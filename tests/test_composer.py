"""Tests for the composer module — JSON extraction and draft validation."""

import sys, os
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from composer import _extract_json, _validate_draft, _enforce_signoff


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

    def test_preamble_before_json(self):
        text = 'Here is the draft:\n{"to": "a@b.com", "subject": "Hi", "body": "Hello"}'
        result = _extract_json(text)
        assert result["to"] == "a@b.com"

    def test_explanation_after_json(self):
        text = '{"to": "a@b.com", "subject": "Hi", "body": "Hello"}\n\nI kept the tone casual.'
        result = _extract_json(text)
        assert result["to"] == "a@b.com"

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="Could not extract JSON"):
            _extract_json("")

    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="Could not extract JSON"):
            _extract_json("Sure, here is your email draft.")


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


class TestEnforceSignoff:
    def test_wrong_name_replaced(self):
        body = "Thanks for the update.\n\nBest,\nSasha"
        result = _enforce_signoff(body, "Charles")
        assert result.endswith("Best,\nCharles")
        assert "Sasha" not in result

    def test_correct_name_kept(self):
        body = "Thanks for the update.\n\nCheers,\nCharles"
        result = _enforce_signoff(body, "Charles")
        assert result.endswith("Cheers,\nCharles")

    def test_various_signoffs(self):
        for signoff in ["Best,", "Regards,", "Thanks,", "Sincerely,", "Kind regards,", "V/R"]:
            body = f"Hello.\n\n{signoff}\nSartain"
            result = _enforce_signoff(body, "Charles")
            assert "Charles" in result
            assert "Sartain" not in result

    def test_no_signoff_unchanged(self):
        body = "Just a quick note with no sign-off"
        result = _enforce_signoff(body, "Charles")
        assert result == body

    def test_full_name_kept(self):
        body = "Hello.\n\nBest,\nCharles Humphrey"
        result = _enforce_signoff(body, "Charles", "Charles Humphrey")
        assert "Charles Humphrey" in result
