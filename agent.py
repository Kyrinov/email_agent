import logging
import re

from classifier import classify_intent
from composer import compose_email, compose_reply, revise_email
from email_config import EmailAgentConfig
from gmail_client import GmailClient, OAuthRequired
from guardrails import RateLimiter, sanitize_error, validate_email_address
from store import EmailStore
from style_engine import StyleEngine
from summariser import summarise_inbox

log = logging.getLogger(__name__)
audit_log = logging.getLogger("email_agent.audit")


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

    async def handle(self, prompt: str, chat_id: int, intent_override: str = None) -> str:
        """Main entry point — classify intent and dispatch.

        If intent_override is provided (e.g. from /read, /reply commands),
        skip the LLM classifier and use the given intent directly.
        """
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

        # Classify intent — either from override or via Haiku
        if intent_override:
            intent = intent_override
            params = {}
            follow_up = None
        else:
            context = self.store.get_conversation_context(chat_id)
            classification = await classify_intent(
                prompt, context, self.config.haiku_model)
            intent = classification["intent"]
            params = classification.get("params", {})
            follow_up = classification.get("follow_up")

        log.info("Email agent intent=%s params=%s follow_up=%s prompt=%r chat_id=%d",
                 intent, params, follow_up, prompt[:100], chat_id)

        try:
            if intent == "sync":
                result = await self._handle_sync()
            elif intent == "lookup":
                result = await self._handle_lookup(prompt, params)
            elif intent == "compose":
                result = await self._handle_compose(prompt, chat_id, params)
            elif intent == "read":
                result = await self._handle_read(prompt, chat_id, params)
            elif intent == "reply":
                result = await self._handle_reply(prompt, chat_id, params)
            elif intent == "search":
                result = await self._handle_search(prompt, chat_id, params)
            else:
                result = await self._handle_inbox()

            # Update conversation context after successful handling
            self._update_context(chat_id, intent, prompt, params)

            # Handle compound intents (e.g. "read and reply")
            if follow_up == "reply" and intent == "read":
                instructions = params.get("instructions", "Write a suitable reply.")
                reply_result = await self._handle_reply(
                    instructions, chat_id, {"instructions": instructions})
                self._update_context(chat_id, "reply", prompt, params)
                result += "\n\n" + reply_result

            return result
        except Exception as e:
            log.error("Email agent error (intent=%s): %s", intent, e, exc_info=True)
            return f"Something went wrong: {sanitize_error(e)}"

    def _update_context(self, chat_id: int, intent: str, prompt: str, params: dict):
        """Store conversation context for future intent classification."""
        summary = f"User action: {intent}"

        if intent == "read":
            ctx_email = self.store.get_context_email(chat_id)
            if ctx_email:
                summary = (f"User read email from {ctx_email.get('sender', '?')} "
                           f"about '{ctx_email.get('subject', '?')}'")
        elif intent == "search":
            query = params.get("query", prompt[:80])
            summary = f"User searched for: {query}"
        elif intent == "compose":
            name = params.get("recipient_name", "someone")
            summary = f"User composed an email to {name}"
        elif intent == "reply":
            summary = "User drafted a reply to the last-read email"
        elif intent == "lookup":
            name = params.get("recipient_name", "?")
            summary = f"User looked up contact: {name}"
        elif intent == "inbox":
            summary = "User checked their inbox"

        self.store.save_conversation_context(chat_id, intent, summary)

    async def _handle_inbox(self) -> str:
        emails = await self.gmail.fetch_inbox(self.config.inbox_fetch_limit)
        if not emails:
            return "Your inbox is empty."
        return await summarise_inbox(emails, self.config.haiku_model)

    async def _handle_compose(self, prompt: str, chat_id: int, params: dict = None) -> str:
        if not self.style.is_synced():
            await self.style.sync_sent_emails()

        style_context = self.style.get_style_context(prompt)
        draft = await compose_email(prompt, style_context, self.config.sonnet_model,
                                    user_name=self.config.user_name,
                                    user_full_name=self.config.user_full_name)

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

    async def _handle_search(self, prompt: str, chat_id: int = 0, params: dict = None) -> str:
        params = params or {}
        query = params.get("query") or prompt
        emails = await self.gmail.search(query, n=5)
        if not emails:
            return f"No emails found matching that search."
        if chat_id:
            self.store.save_search_results(chat_id, emails)
        lines = [f"Found {len(emails)} email(s):\n"]
        for i, e in enumerate(emails, 1):
            lines.append(
                f"{i}. From: {e.get('sender', '')}\n"
                f"   Subject: {e.get('subject', '(no subject)')}\n"
                f"   {e.get('snippet', '')}"
            )
        lines.append("\n---\nUse /read N to open an email (e.g. /read 1).")
        return "\n\n".join(lines)

    async def _handle_read(self, prompt: str, chat_id: int, params: dict = None) -> str:
        """Read a specific email — by number from search results, or by search query."""
        params = params or {}
        email_number = params.get("email_number")

        # Fallback: detect bare numbers in the prompt (e.g. "/read 3")
        if email_number is None:
            num_match = re.match(r"^\s*(\d+)\s*$", prompt.strip())
            if num_match:
                email_number = int(num_match.group(1))

        # Pick by number from search results
        if email_number is not None:
            result = self.store.get_search_result(chat_id, email_number)
            if not result:
                return (f"No email #{email_number} in your last search results. "
                        "Use /email search <query> first, then /read N.")
            email_id = result["email_id"]
        else:
            # Use classifier-extracted query, or fall back to the raw prompt
            query = params.get("query") or prompt
            emails = await self.gmail.search(query, n=5)
            if not emails:
                return f"No emails found matching '{query}'."
            self.store.save_search_results(chat_id, emails)
            email_id = emails[0]["id"]

        # Fetch and display the full email
        email_data = await self.gmail.fetch_email(email_id)
        self.store.save_context_email(chat_id, email_data)
        audit_log.info("EMAIL_READ chat_id=%d email_id=%s", chat_id, email_id)

        body = email_data.get("body", "")
        if len(body) > 3000:
            body = body[:3000] + "\n\n[... truncated — email is very long ...]"

        header = (
            f"From: {email_data.get('sender', '')}\n"
            f"Subject: {email_data.get('subject', '')}\n"
            f"Date: {email_data.get('date', '')}\n"
            f"{'─' * 40}\n"
        )

        footer = (
            f"\n{'─' * 40}\n"
            f"Reply with /reply <instructions> to draft a response."
        )

        result_text = header + body + footer

        # If search found multiple results, show the list above the email
        if email_number is None and len(emails) > 1:
            lines = ["Reading the most recent match. Other results:\n"]
            for i, e in enumerate(emails, 1):
                marker = "→" if i == 1 else " "
                lines.append(
                    f"{marker} {i}. From: {e.get('sender', '')}\n"
                    f"     Subject: {e.get('subject', '(no subject)')}"
                )
            lines.append("")
            result_text = "\n".join(lines) + result_text

        return result_text

    async def _handle_reply(self, prompt: str, chat_id: int, params: dict = None) -> str:
        """Draft a reply to the last-read email."""
        params = params or {}
        context_email = self.store.get_context_email(chat_id)
        if not context_email:
            return ("No email to reply to. First read an email:\n"
                    "• /email search <query> → then /read N\n"
                    "• /read <query> (e.g. /read email from John)")

        # Use classifier-extracted instructions, or fall back to the raw prompt
        instructions = params.get("instructions") or prompt
        if not instructions or instructions == prompt:
            # If the prompt IS the raw input, it's fine — pass it through
            pass
        if not instructions.strip():
            instructions = "Write a suitable reply."

        if not self.style.is_synced():
            await self.style.sync_sent_emails()

        style_context = self.style.get_style_context(
            context_email.get("subject", ""))

        draft = await compose_reply(
            original_email=context_email,
            instructions=instructions,
            style_context=style_context,
            model=self.config.sonnet_model,
            user_name=self.config.user_name,
            user_full_name=self.config.user_full_name,
        )

        to_addr = draft.get("to", "")
        subject = draft.get("subject", "")
        body = draft.get("body", "")

        self.store.save_draft(chat_id, to_addr, subject, body)
        audit_log.info("REPLY_DRAFTED chat_id=%d to=%s subject=%s", chat_id, to_addr, subject)

        warning = ""
        if not to_addr:
            warning = "\n⚠️ Could not determine recipient — use /revise to add one.\n"

        return (
            f"Reply draft ready:\n\n"
            f"To: {to_addr}\n"
            f"Subject: {subject}\n\n"
            f"{body}\n\n"
            f"{warning}"
            f"---\n"
            f"Reply /send to send, or /revise followed by your feedback to edit."
        )

    async def _handle_lookup(self, prompt: str, params: dict = None) -> str:
        """Find email addresses matching a name from inbox and sent mail."""
        params = params or {}
        name = params.get("recipient_name", "").strip()

        if not name:
            # Fallback: extract name from raw prompt
            name = re.sub(
                r"\b(lookup|look\s+up|address\s+for|email\s+for|contact\s+for|"
                r"who\s+is|email\s+address\s+for|find|get|me|the|please)\b",
                "", prompt, flags=re.IGNORECASE
            )
            name = re.sub(r"\s+", " ", name).strip().strip("?.,!'\"")

        if not name:
            return "Please include a name to look up. Example: 'lookup John Smith'"

        contacts = await self.gmail.find_contacts(name, n=30)
        if not contacts:
            return f"No email addresses found for '{name}'."

        lines = [f"Email addresses for '{name}':\n"]
        for c in contacts:
            display = c.get("name", "")
            email = c.get("email", "")
            if display and display.lower() != email.split("@")[0].lower():
                lines.append(f"  {display} — {email}")
            else:
                lines.append(f"  {email}")
        return "\n".join(lines)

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
            new_draft = await revise_email(draft, feedback, style_context, self.config.sonnet_model,
                                         user_name=self.config.user_name,
                                         user_full_name=self.config.user_full_name)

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
