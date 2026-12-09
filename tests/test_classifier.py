"""Tests for the classifier module — Haiku-based intent classification."""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from dataclasses import dataclass

from classifier import classify_intent


@dataclass
class MockContent:
    text: str


@dataclass
class MockMessage:
    content: list

    @classmethod
    def from_text(cls, text: str):
        return cls(content=[MockContent(text=text)])


def _mock_client(response_text: str):
    """Create a mocked AsyncAnthropic client that returns the given text."""
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = MockMessage.from_text(response_text)
    return mock_client


@pytest.mark.asyncio
async def test_classify_inbox():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "inbox", "params": {}, "follow_up": null}')
        result = await classify_intent("check my mail", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "inbox"
        assert result["follow_up"] is None


@pytest.mark.asyncio
async def test_classify_read_with_number():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "read", "params": {"email_number": 3}, "follow_up": null}')
        result = await classify_intent("read 3", {"last_action": "search"}, "claude-haiku-4-5-20251001")
        assert result["intent"] == "read"
        assert result["params"]["email_number"] == 3


@pytest.mark.asyncio
async def test_classify_reply():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "reply", "params": {"instructions": "sounds good, tell them yes"}, "follow_up": null}')
        ctx = {"last_action": "read", "summary": "User read email from Barbara about dinner"}
        result = await classify_intent("sounds good, tell them yes", ctx, "claude-haiku-4-5-20251001")
        assert result["intent"] == "reply"
        assert "sounds good" in result["params"]["instructions"]


@pytest.mark.asyncio
async def test_classify_compose():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "compose", "params": {"recipient_email": "bob@test.com", '
            '"instructions": "ask about the meeting"}, "follow_up": null}')
        result = await classify_intent(
            "send bob@test.com an email about the meeting", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "compose"
        assert result["params"]["recipient_email"] == "bob@test.com"


@pytest.mark.asyncio
async def test_classify_compound_read_and_reply():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "read", "params": {"query": "Barbara Humphrey"}, "follow_up": "reply"}')
        result = await classify_intent(
            "read Barbara's email and draft a reply", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "read"
        assert result["follow_up"] == "reply"


@pytest.mark.asyncio
async def test_classify_search():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "search", "params": {"query": "invoices from January"}, "follow_up": null}')
        result = await classify_intent("find invoices from January", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "search"
        assert "invoices" in result["params"]["query"]


@pytest.mark.asyncio
async def test_classify_lookup():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "lookup", "params": {"recipient_name": "John Smith"}, "follow_up": null}')
        result = await classify_intent("what is John Smith's email?", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "lookup"


@pytest.mark.asyncio
async def test_invalid_intent_defaults_to_inbox():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "delete_everything", "params": {}, "follow_up": null}')
        result = await classify_intent("whatever", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "inbox"


@pytest.mark.asyncio
async def test_api_error_defaults_to_inbox():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create.side_effect = RuntimeError("API down")
        mock_cls.return_value = mock_client
        result = await classify_intent("check mail", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "inbox"


@pytest.mark.asyncio
async def test_malformed_json_defaults_to_inbox():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client("not valid json at all")
        result = await classify_intent("hello", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "inbox"


@pytest.mark.asyncio
async def test_invalid_follow_up_ignored():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "read", "params": {}, "follow_up": "delete"}')
        result = await classify_intent("read email", None, "claude-haiku-4-5-20251001")
        assert result["follow_up"] is None


@pytest.mark.asyncio
async def test_email_number_coercion():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '{"intent": "read", "params": {"email_number": "2"}, "follow_up": null}')
        result = await classify_intent("read 2", None, "claude-haiku-4-5-20251001")
        assert result["params"]["email_number"] == 2
        assert isinstance(result["params"]["email_number"], int)


@pytest.mark.asyncio
async def test_context_passed_to_api():
    """Verify conversation context is included in the API call."""
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = _mock_client(
            '{"intent": "reply", "params": {}, "follow_up": null}')
        mock_cls.return_value = mock_client
        ctx = {"last_action": "read", "summary": "User read email from Bob about project"}
        await classify_intent("write back", ctx, "claude-haiku-4-5-20251001")
        # Check that context was included in the user message
        call_args = mock_client.messages.create.call_args
        user_content = call_args.kwargs["messages"][0]["content"]
        assert "read" in user_content
        assert "Bob" in user_content


@pytest.mark.asyncio
async def test_markdown_fences_stripped():
    with patch("classifier.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = _mock_client(
            '```json\n{"intent": "search", "params": {"query": "test"}, "follow_up": null}\n```')
        result = await classify_intent("search test", None, "claude-haiku-4-5-20251001")
        assert result["intent"] == "search"
