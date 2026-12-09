"""Haiku-based intent classifier for the email agent.

Replaces keyword-matching with LLM understanding of user intent,
with conversation context for follow-up handling.
"""

import json
import logging
import re

import anthropic

log = logging.getLogger(__name__)

_VALID_INTENTS = frozenset({"inbox", "search", "read", "reply", "compose", "lookup", "sync"})

_CLASSIFY_SYSTEM = """\
You are an intent classifier for an email assistant. Given a user message and \
conversation context, classify the intent and extract parameters.

Return ONLY a JSON object:
{
  "intent": one of "inbox", "search", "read", "reply", "compose", "lookup", "sync",
  "params": {
    "query": "search/read query if applicable",
    "email_number": integer if user references a number like 'read 3' or just '3',
    "recipient_name": "name if composing or looking up a contact",
    "recipient_email": "email address if present in the message",
    "instructions": "what the user wants to say or do (for reply/compose)"
  },
  "follow_up": null or "reply" (if user wants a compound action like "read and reply")
}

Intent definitions:
- "inbox": checking mail, what's new, unread messages
- "search": looking for emails by keyword, sender, or topic
- "read": opening/reading a specific email — by number from search results, or by description
- "reply": responding to an already-read email
- "compose": writing a NEW email to someone (not a reply)
- "lookup": finding someone's email address by name
- "sync": refreshing writing style data

Context rules:
- If the user just read an email and says "reply", "write back", "sounds good tell them", \
or anything about responding — that's "reply", NOT "compose".
- If the user just searched and says a bare number like "3" or "open 3" — that's "read" \
with email_number=3.
- If the user says "read X's email and reply" or "read and draft a reply" — \
intent is "read" with follow_up="reply".
- If ambiguous and there IS conversation context from a recent email action, \
lean toward the contextual interpretation rather than defaulting to "inbox".
- Only return "inbox" when the user clearly wants to see their inbox or there's \
genuinely no way to interpret the message.

Omit null/empty fields from params. Only return the JSON object."""


async def classify_intent(message: str, context: dict | None, model: str) -> dict:
    """Classify user intent via Haiku. Returns dict with intent, params, follow_up.

    Always returns a valid result — falls back to inbox on any error.
    """
    client = anthropic.AsyncAnthropic()

    user_content = f"User message: {message}"
    if context:
        user_content += (
            f"\n\nConversation context:\n"
            f"- Last action: {context.get('last_action', 'none')}\n"
            f"- Details: {context.get('summary', 'none')}"
        )
    else:
        user_content += "\n\nConversation context: none (fresh session)"

    try:
        msg = await client.messages.create(
            model=model,
            max_tokens=256,
            system=_CLASSIFY_SYSTEM,
            messages=[{"role": "user", "content": user_content}],
        )
        raw = msg.content[0].text.strip()

        # Strip markdown fences if present
        if "```" in raw:
            raw = re.sub(r"```[a-z]*\n?", "", raw)
            raw = re.sub(r"\n?```", "", raw)
            raw = raw.strip()

        result = json.loads(raw)

        # Validate intent
        intent = result.get("intent", "inbox")
        if intent not in _VALID_INTENTS:
            log.warning("Classifier returned unknown intent '%s', defaulting to inbox", intent)
            intent = "inbox"

        params = result.get("params", {})
        # Coerce email_number to int if present
        if "email_number" in params:
            try:
                params["email_number"] = int(params["email_number"])
            except (ValueError, TypeError):
                del params["email_number"]

        follow_up = result.get("follow_up")
        if follow_up not in (None, "reply"):
            follow_up = None

        return {"intent": intent, "params": params, "follow_up": follow_up}

    except Exception as e:
        log.warning("Intent classification failed, defaulting to inbox: %s", e)
        return {"intent": "inbox", "params": {}, "follow_up": None}
