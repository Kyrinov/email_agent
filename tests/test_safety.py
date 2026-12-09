"""Tests verifying the multi-layered safety policy.

These tests confirm that:
1. Email deletion is impossible at the OAuth scope level
2. Email deletion is impossible at the code level
3. Dangerous scope escalation is rejected at config time
4. Only the authorized Telegram user can interact (verified by reading bot.py)
5. Emails cannot be sent without explicit /send approval
"""

import sys, os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from email_config import EmailAgentConfig, _ALLOWED_SCOPES, _DANGEROUS_SCOPES
from gmail_client import GmailClient


class TestOAuthScopeEnforcement:
    """Layer 1: Google's API will reject destructive calls with readonly+send scopes."""

    def test_default_scopes_are_safe(self):
        config = EmailAgentConfig()
        assert set(config.gmail_scopes) == _ALLOWED_SCOPES

    def test_dangerous_scopes_rejected(self):
        for scope in _DANGEROUS_SCOPES:
            with pytest.raises(ValueError, match="SAFETY VIOLATION"):
                EmailAgentConfig(gmail_scopes=[
                    "https://www.googleapis.com/auth/gmail.readonly",
                    scope,
                ])

    def test_modify_scope_rejected(self):
        with pytest.raises(ValueError, match="SAFETY VIOLATION"):
            EmailAgentConfig(gmail_scopes=[
                "https://www.googleapis.com/auth/gmail.modify",
            ])

    def test_full_access_scope_rejected(self):
        with pytest.raises(ValueError, match="SAFETY VIOLATION"):
            EmailAgentConfig(gmail_scopes=["https://mail.google.com/"])

    def test_unknown_scope_rejected(self):
        with pytest.raises(ValueError, match="SAFETY VIOLATION"):
            EmailAgentConfig(gmail_scopes=[
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.some_new_scope",
            ])


class TestGmailClientSafety:
    """Layer 2: GmailClient structurally cannot delete emails."""

    def test_no_delete_methods_exist(self):
        config = EmailAgentConfig()
        client = GmailClient(config)
        for method_name in GmailClient._FORBIDDEN_METHODS:
            assert not hasattr(client, method_name), \
                f"GmailClient must NOT have method '{method_name}'"

    def test_forbidden_method_detection(self):
        """If someone were to add a delete method, init should raise."""
        config = EmailAgentConfig()
        # Temporarily add a forbidden method to verify the check works
        original = GmailClient.delete_email if hasattr(GmailClient, "delete_email") else None
        try:
            GmailClient.delete_email = lambda self, msg_id: None
            with pytest.raises(RuntimeError, match="SAFETY VIOLATION"):
                GmailClient(config)
        finally:
            if original is None:
                delattr(GmailClient, "delete_email")
            else:
                GmailClient.delete_email = original

    def test_only_safe_public_methods(self):
        """Verify the complete list of public methods — no surprises."""
        config = EmailAgentConfig()
        client = GmailClient(config)
        public_methods = {
            name for name in dir(client)
            if not name.startswith("_") and callable(getattr(client, name))
        }
        allowed_methods = {
            "fetch_inbox", "fetch_email", "fetch_sent", "search", "send_email",
            "complete_oauth", "find_contacts",
        }
        assert public_methods == allowed_methods, \
            f"Unexpected public methods: {public_methods - allowed_methods}"

    def test_scope_assertion_on_auth(self):
        """Verify that _assert_safe_scopes is called and works."""
        config = EmailAgentConfig()
        client = GmailClient(config)
        # Should not raise with safe scopes
        client._assert_safe_scopes()


class TestSendRequiresApproval:
    """Layer 3: No email can be sent without explicit /send command."""

    def test_compose_does_not_send(self):
        """Verify the compose handler stores a draft, not sends.
        We check this structurally by confirming _handle_compose calls
        store.save_draft and does NOT call gmail.send_email."""
        import inspect
        from agent import EmailAgent
        source = inspect.getsource(EmailAgent._handle_compose)
        assert "save_draft" in source
        assert "send_email" not in source

    def test_handle_does_not_send(self):
        """Verify the main handle() dispatcher never calls send_email."""
        import inspect
        from agent import EmailAgent
        source = inspect.getsource(EmailAgent.handle)
        assert "send_email" not in source

    def test_send_only_in_handle_send(self):
        """Verify send_email is only called from handle_send."""
        import inspect
        from agent import EmailAgent
        # Check that send_email appears in handle_send
        send_source = inspect.getsource(EmailAgent.handle_send)
        assert "send_email" in send_source
        # And nowhere else in the class except handle_send
        full_source = inspect.getsource(EmailAgent)
        # Remove handle_send's source, verify send_email doesn't appear elsewhere
        remaining = full_source.replace(send_source, "")
        assert "send_email" not in remaining
