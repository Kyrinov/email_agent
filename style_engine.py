import logging
import re
import string

from email_config import EmailAgentConfig
from gmail_client import GmailClient
from store import EmailStore

log = logging.getLogger(__name__)

# Patterns that look like secrets/codes and trigger model refusals
_SENSITIVE_PATTERNS = re.compile(
    r"("
    r"[A-Za-z0-9\-_]{20,}"          # long tokens/hashes
    r"|https?://\S{50,}"             # very long URLs (often contain tokens)
    r"|code[:\s]+\S{6,}"             # "code: XXXXXX" patterns
    r"|verify[:\s]+\S{6,}"          # verification codes
    r"|password[:\s]+\S+"            # passwords
    r"|Bearer\s+\S+"                 # auth headers
    r"|sk-[a-zA-Z0-9\-_]+"          # API keys
    r"|ghp_[a-zA-Z0-9]+"            # GitHub tokens
    r")",
    re.IGNORECASE,
)

_STOPWORDS = {
    "to", "the", "a", "an", "is", "are", "about", "for", "re", "fwd",
    "hi", "hey", "hello", "and", "or", "in", "on", "at", "of", "with",
    "it", "i", "you", "we", "my", "your", "our", "this", "that", "was",
    "be", "have", "has", "had", "will", "just", "from", "up", "by",
}


def _keywords(text: str) -> list[str]:
    """Tokenise text into lowercase keywords, stripping stopwords and punctuation."""
    tokens = text.lower().translate(str.maketrans("", "", string.punctuation)).split()
    return [t for t in tokens if t not in _STOPWORDS and len(t) > 2]


class StyleEngine:
    def __init__(self, gmail_client: GmailClient, store: EmailStore, config: EmailAgentConfig):
        self.gmail = gmail_client
        self.store = store
        self.config = config

    async def sync_sent_emails(self) -> int:
        """Fetch sent emails from Gmail and upsert into local store."""
        log.info("Syncing sent emails (limit=%d)...", self.config.sent_fetch_limit)
        emails = await self.gmail.fetch_sent(self.config.sent_fetch_limit)
        count = self.store.upsert_sent_emails(emails)
        log.info("Synced %d sent emails", count)
        return self.store.count_sent_emails()

    def get_style_context(self, topic: str, max_examples: int = 6) -> str:
        """Return a formatted block of sent email examples relevant to topic."""
        if not self.is_synced():
            return ""

        keywords = _keywords(topic)
        if keywords:
            examples = self.store.search_sent_emails(keywords, limit=max_examples)
        else:
            examples = []

        # Fall back to most recent if not enough keyword matches
        if len(examples) < 3:
            examples = self.store.get_sent_emails(limit=max_examples)

        if not examples:
            return ""

        body_limit = self.config.style_example_body_limit
        lines = ["--- WRITING STYLE EXAMPLES (from your sent emails) ---", ""]
        included = 0
        for e in examples:
            recipient = e.get("recipient", "")
            subject = e.get("subject", "(no subject)")
            body = (e.get("body") or "").strip()[:body_limit]
            # Skip examples that contain tokens/codes/secrets — they cause model refusals
            if _SENSITIVE_PATTERNS.search(body) or _SENSITIVE_PATTERNS.search(subject):
                continue
            included += 1
            lines.append(f"Example {included} — To: {recipient} | Subject: {subject}")
            lines.append(body)
            lines.append("")
        lines.append("--- END EXAMPLES ---")
        if included == 0:
            return ""
        return "\n".join(lines)

    def is_synced(self) -> bool:
        return self.store.count_sent_emails() > 0
