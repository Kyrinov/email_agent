"""Tests for the agent module — handler dispatch, input validation, rate limiting."""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from agent import EmailAgent


class TestHandleDispatch:
    """Verify that intent_override routes to the correct handler."""

    @pytest.fixture
    def agent(self):
        """Create an EmailAgent with mocked dependencies."""
        with patch("agent.GmailClient"), \
             patch("agent.EmailStore"), \
             patch("agent.StyleEngine"), \
             patch("agent.EmailAgentConfig") as mock_config:
            mock_config.return_value.rate_limit_per_minute = 60
            mock_config.return_value.max_prompt_length = 2000
            mock_config.return_value.db_path = ":memory:"
            a = EmailAgent()
            a._authenticated = True  # skip auth
            return a

    @pytest.mark.asyncio
    async def test_read_override(self, agent):
        agent._handle_read = AsyncMock(return_value="email body here")
        result = await agent.handle("Barbara Humphrey", 42, intent_override="read")
        agent._handle_read.assert_called_once()
        assert "email body here" in result

    @pytest.mark.asyncio
    async def test_reply_override(self, agent):
        agent._handle_reply = AsyncMock(return_value="reply draft")
        result = await agent.handle("sounds good", 42, intent_override="reply")
        agent._handle_reply.assert_called_once()
        assert "reply draft" in result

    @pytest.mark.asyncio
    async def test_search_override(self, agent):
        agent._handle_search = AsyncMock(return_value="found 3 emails")
        result = await agent.handle("invoices", 42, intent_override="search")
        agent._handle_search.assert_called_once()

    @pytest.mark.asyncio
    async def test_compose_override(self, agent):
        agent._handle_compose = AsyncMock(return_value="draft ready")
        result = await agent.handle("email to Bob", 42, intent_override="compose")
        agent._handle_compose.assert_called_once()

    @pytest.mark.asyncio
    async def test_lookup_override(self, agent):
        agent._handle_lookup = AsyncMock(return_value="found contacts")
        result = await agent.handle("John Smith", 42, intent_override="lookup")
        agent._handle_lookup.assert_called_once()

    @pytest.mark.asyncio
    async def test_inbox_override(self, agent):
        agent._handle_inbox = AsyncMock(return_value="inbox summary")
        result = await agent.handle("", 42, intent_override="inbox")
        agent._handle_inbox.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_override(self, agent):
        agent._handle_sync = AsyncMock(return_value="synced 50")
        result = await agent.handle("", 42, intent_override="sync")
        agent._handle_sync.assert_called_once()

    @pytest.mark.asyncio
    async def test_no_override_calls_classifier(self, agent):
        """Without intent_override, the classifier should be called."""
        agent.store.get_conversation_context = MagicMock(return_value=None)
        agent._handle_inbox = AsyncMock(return_value="inbox")
        agent._update_context = MagicMock()
        with patch("agent.classify_intent", new_callable=AsyncMock) as mock_classify:
            mock_classify.return_value = {"intent": "inbox", "params": {}, "follow_up": None}
            await agent.handle("check my mail", 42)
            mock_classify.assert_called_once()

    @pytest.mark.asyncio
    async def test_compound_read_and_reply(self, agent):
        """follow_up='reply' after read should trigger both handlers."""
        agent.store.get_conversation_context = MagicMock(return_value=None)
        agent._handle_read = AsyncMock(return_value="email content")
        agent._handle_reply = AsyncMock(return_value="reply draft")
        agent._update_context = MagicMock()
        with patch("agent.classify_intent", new_callable=AsyncMock) as mock_classify:
            mock_classify.return_value = {
                "intent": "read",
                "params": {"query": "Barbara"},
                "follow_up": "reply",
            }
            result = await agent.handle("read Barbara's email and reply", 42)
            agent._handle_read.assert_called_once()
            agent._handle_reply.assert_called_once()
            assert "email content" in result
            assert "reply draft" in result


class TestRateLimiting:
    @pytest.mark.asyncio
    async def test_rate_limit_blocks(self):
        with patch("agent.GmailClient"), \
             patch("agent.EmailStore"), \
             patch("agent.StyleEngine"), \
             patch("agent.EmailAgentConfig") as mock_config:
            mock_config.return_value.rate_limit_per_minute = 1
            mock_config.return_value.max_prompt_length = 2000
            mock_config.return_value.db_path = ":memory:"
            agent = EmailAgent()
            agent._authenticated = True
            agent._handle_inbox = AsyncMock(return_value="inbox")
            agent.store.get_conversation_context = MagicMock(return_value=None)
            agent._update_context = MagicMock()
            with patch("agent.classify_intent", new_callable=AsyncMock) as mock_classify:
                mock_classify.return_value = {"intent": "inbox", "params": {}, "follow_up": None}
                await agent.handle("check mail", 42)  # first request OK
                result = await agent.handle("check again", 42)  # second blocked
                assert "too quickly" in result


class TestInputValidation:
    @pytest.mark.asyncio
    async def test_prompt_too_long(self):
        with patch("agent.GmailClient"), \
             patch("agent.EmailStore"), \
             patch("agent.StyleEngine"), \
             patch("agent.EmailAgentConfig") as mock_config:
            mock_config.return_value.rate_limit_per_minute = 60
            mock_config.return_value.max_prompt_length = 100
            mock_config.return_value.db_path = ":memory:"
            agent = EmailAgent()
            result = await agent.handle("x" * 200, 42)
            assert "too long" in result
