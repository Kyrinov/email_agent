import logging

from composer import compose_email, revise_email
from email_config import EmailAgentConfig
from gmail_client import GmailClient, OAuthRequired
from guardrails import RateLimiter, sanitize_error, validate_email_address
from store import EmailStore
from style_engine import StyleEngine
from summariser import summarise_inbox

log = logging.getLogger(__name__)
audit_log = logging.getLogger("email_agent.audit")

_COMPOSE_KEYWORDS = {"compose", "write", "draft", "email to", "send email", "send an email", "message to"}
_INBOX_KEYWORDS = {"inbox", "emails", "mail", "check mail", "check email", "unread", "new email", "any email"}
_SEARCH_KEYWORDS = {"show", "read", "find", "search", "from", "look for"}
_SYNC_KEYWORDS = {"sync", "resync", "refresh style", "update style"}


def _intent(prompt: str) -> str:
    lower = prompt.lower()
    if any(kw in lower for kw in _SYNC_KEYWORDS):
        return "sync"
    if any(kw in lower for kw in _COMPOSE_KEYWORDS):
        return "compose"
    if any(kw in lower for kw in _INBOX_KEYWORDS):
        return "inbox"
    if any(kw in lower for kw in _SEARCH_KEYWORDS):
        return "search"
    return "inbox"  # default


class EmailAgent:
    def __init__(self):
        self.config = EmailAgentConfig()
        self.gmail = GmailClient(self.config)
        self.store = EmailStore(self.config.db_path)
        self.style = StyleEngine(self.gmail, self.store, self.config)
        self._authenticated = False
        self._limiter = RateLimiter(self.config.rate_limit_per_minute)

    def ensure_auth(self) -> None:
        if not self._authenticated:
            self.gmail._authenticate()
            self._authenticated = True

    async def handle(self, prompt: str, chat_id: int) -> str:
        """Main entry point — dispatch based on intent."""
        if not self._limiter.check(chat_id):
            return "You're sending requests too quickly. Please wait a moment."

        if len(prompt) > self.config.max_prompt_length:
            return f"Message too long (max {self.config.max_prompt_length} characters)."

        try:
            self.ensure_auth()
        except OAuthRequired as e:
            return (
                "Gmail authentication required. Please:\n\n"
                f"1. Open this link:\n{e.auth_url}\n\n"
                "2. Sign in and authorize the app\n"
                "3. Copy the code and send it here as:\n"
                "/auth YOUR_CODE"
            )
        except FileNotFoundError:
            return "Gmail setup required. Please complete OAuth configuration."
        except Exception as e:
            log.error("Auth failed: %s", e)
            return "Gmail authentication failed. Check credentials and try again."

        intent = _intent(prompt)
        log.info("Email agent intent=%s for chat_id=%d", intent, chat_id)

        try:
            if intent == "sync":
                return await self._handle_sync()
            elif intent == "compose":
                return await self._handle_compose(prompt, chat_id)
            elif intent == "search":
                return await self._handle_search(prompt)
            else:
                return await self._handle_inbox()
        except Exception as e:
            log.error("Email agent error (intent=%s): %s", intent, e, exc_info=True)
            return f"Something went wrong: {sanitize_error(e)}"

    async def _handle_inbox(self) -> str:
        emails = await self.gmail.fetch_inbox(self.config.inbox_fetch_limit)
        if not emails:
            return "Your inbox is empty."
        return await summarise_inbox(emails, self.config.haiku_model)

    async def _handle_compose(self, prompt: str, chat_id: int) -> str:
        if not self.style.is_synced():
            await self.style.sync_sent_emails()

        style_context = self.style.get_style_context(prompt)
        draft = await compose_email(prompt, style_context, self.config.sonnet_model)

        to_addr = draft.get("to", "")
        subject = draft.get("subject", "")
        body = draft.get("body", "")

        self.store.save_draft(chat_id, to_addr, subject, body)
        audit_log.info("DRAFT_CREATED chat_id=%d to=%s subject=%s", chat_id, to_addr, subject)

        warning = ""
        if not to_addr:
            warning = "\n⚠️ No recipient detected — use /revise to add one before sending.\n"

        return (
            f"Draft ready:\n\n"
            f"To: {to_addr}\n"
            f"Subject: {subject}\n\n"
            f"{body}\n\n"
            f"{warning}"
            f"---\n"
            f"Reply /send to send, or /revise followed by your feedback to edit."
        )

    async def _handle_search(self, prompt: str) -> str:
        emails = await self.gmail.search(prompt, n=5)
        if not emails:
            return "No emails found matching that search."
        lines = [f"Found {len(emails)} email(s):\n"]
        for e in emails:
            lines.append(
                f"• From: {e.get('sender', '')}\n"
                f"  Subject: {e.get('subject', '(no subject)')}\n"
                f"  {e.get('snippet', '')}"
            )
        return "\n\n".join(lines)

    async def _handle_sync(self) -> str:
        count = await self.style.sync_sent_emails()
        return f"Synced {count} sent emails for style reference."

    async def handle_auth(self, code: str) -> str:
        """Complete OAuth flow with the authorization code from the user."""
        try:
            self.gmail.complete_oauth(code.strip())
            self._authenticated = True
            audit_log.info("OAUTH_COMPLETED")
            return "Gmail authenticated successfully! You can now use email commands."
        except Exception as e:
            log.error("OAuth completion failed: %s", e, exc_info=True)
            return f"Authentication failed: {sanitize_error(e)}"

    async def handle_send(self, chat_id: int) -> str:
        """Send the pending draft for this chat session."""
        if not self._limiter.check(chat_id):
            return "You're sending requests too quickly. Please wait a moment."

        draft = self.store.get_draft(chat_id, ttl_hours=self.config.draft_ttl_hours)
        if not draft:
            return "No pending draft (drafts expire after 24h). Ask me to draft an email first."

        to_addr = draft["to_addr"]
        if not to_addr or not validate_email_address(to_addr):
            return f"Invalid recipient address '{to_addr}'. Use /revise to fix the recipient."

        try:
            self.ensure_auth()
            await self.gmail.send_email(to_addr, draft["subject"], draft["body"])
            self.store.delete_draft(chat_id)
            audit_log.info("EMAIL_SENT chat_id=%d to=%s subject=%s", chat_id, to_addr, draft["subject"])
            return f"Email sent to {to_addr}."
        except Exception as e:
            log.error("Send failed: %s", e, exc_info=True)
            audit_log.warning("SEND_FAILED chat_id=%d to=%s error=%s", chat_id, to_addr, e)
            return f"Failed to send: {sanitize_error(e)}"

    async def handle_revise(self, feedback: str, chat_id: int) -> str:
        """Revise the pending draft with user feedback."""
        if not self._limiter.check(chat_id):
            return "You're sending requests too quickly. Please wait a moment."

        if len(feedback) > self.config.max_feedback_length:
            return f"Feedback too long (max {self.config.max_feedback_length} characters)."

        draft = self.store.get_draft(chat_id, ttl_hours=self.config.draft_ttl_hours)
        if not draft:
            return "No pending draft to revise (drafts expire after 24h). Ask me to draft an email first."
        try:
            style_context = self.style.get_style_context(draft.get("subject", ""))
            new_draft = await revise_email(draft, feedback, style_context, self.config.sonnet_model)

            to_addr = new_draft.get("to", draft["to_addr"])
            subject = new_draft.get("subject", draft["subject"])
            body = new_draft.get("body", draft["body"])

            self.store.save_draft(chat_id, to_addr, subject, body)
            audit_log.info("DRAFT_REVISED chat_id=%d to=%s subject=%s", chat_id, to_addr, subject)

            return (
                f"Revised draft:\n\n"
                f"To: {to_addr}\n"
                f"Subject: {subject}\n\n"
                f"{body}\n\n"
                f"---\n"
                f"Reply /send to send, or /revise followed by feedback to edit again."
            )
        except Exception as e:
            log.error("Revise failed: %s", e, exc_info=True)
            return f"Failed to revise: {sanitize_error(e)}"
