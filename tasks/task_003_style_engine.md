---
id: task_003
status: PENDING
priority: HIGH
assigned_to: qwen
created_by: claude
created_at: 2026-03-17
depends_on: task_001 (GmailClient), task_002 (EmailStore)
---

# Task 003: Style Engine

## Context

Building an email agent at `/home/charles/email_agent/`. The style engine is responsible
for giving the composer (T005) concrete examples of how the user writes, so that drafted
emails sound like them. It does this by fetching the user's 100 most recent sent emails
from Gmail, caching them locally in SQLite, and at compose time selecting the most
relevant examples by keyword match.

No LLM calls here. No embeddings. Pure retrieval logic.

## Objective

Implement `style_engine.py` — fetches and stores sent emails, selects relevant examples,
formats them as a few-shot context block for the composer.

## Files to Create

- `/home/charles/email_agent/style_engine.py`

## Implementation

### Class: `StyleEngine`

```python
class StyleEngine:
    def __init__(self, gmail_client: GmailClient, store: EmailStore, config: EmailAgentConfig):
        ...

    async def sync_sent_emails(self) -> int:
        """Fetch up to config.sent_fetch_limit sent emails from Gmail and upsert into store.
        Returns count of emails now in store."""

    def get_style_context(self, topic: str, max_examples: int = 6) -> str:
        """Return a formatted string of sent email examples relevant to `topic`.

        Selection logic:
        1. Tokenise `topic` into keywords (split on whitespace, strip punctuation,
           lowercase, drop stopwords: to/the/a/an/is/are/about/for/re/fwd/hi/hey/hello)
        2. Search store for sent emails matching any keyword (store.search_sent_emails)
        3. If fewer than 3 results, fall back to store.get_sent_emails(limit=max_examples)
           to ensure we always have something
        4. Truncate each example body to 300 chars to stay within context limits
        5. Return formatted block (see format below)

        Returns empty string if store has no sent emails (not synced yet).
        """

    def is_synced(self) -> bool:
        """Return True if store has at least 1 sent email."""
```

### Output format for `get_style_context`

```
--- WRITING STYLE EXAMPLES (from your sent emails) ---

Example 1 — To: sarah@example.com | Subject: Project update
Hi Sarah,

Quick update on the project — we're on track for the Friday deadline...

Example 2 — To: john@example.com | Subject: Meeting tomorrow
Hi John,

Just confirming our 10am tomorrow. I'll bring the slides...

--- END EXAMPLES ---
```

Keep it clean and readable. The composer will paste this directly into a prompt.

## Acceptance Criteria

Requires T001 and T002 complete, and valid Gmail credentials in place.

```python
import asyncio
from config import EmailAgentConfig
from gmail_client import GmailClient
from store import EmailStore
from style_engine import StyleEngine

async def test():
    cfg = EmailAgentConfig()
    client = GmailClient(cfg)
    client._authenticate()
    store = EmailStore()
    engine = StyleEngine(client, store, cfg)

    count = await engine.sync_sent_emails()
    print(f"Synced {count} sent emails")
    assert engine.is_synced()

    context = engine.get_style_context("meeting schedule")
    print(context)
    assert "WRITING STYLE EXAMPLES" in context
    assert "Example 1" in context

asyncio.run(test())
```

Expected: prints a formatted block of 1–6 sent email examples relevant to "meeting schedule".

## Completion Report
<!-- qwen fills this in when done -->
_Status: Not started_
