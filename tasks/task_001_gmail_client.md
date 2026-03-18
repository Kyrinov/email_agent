---
id: task_001
status: PENDING
priority: CRITICAL
assigned_to: qwen
created_by: claude
created_at: 2026-03-17
blocked_by: Google Cloud OAuth setup (credentials/client_secret.json must exist)
---

# Task 001: Gmail Client + OAuth Wrapper

## Context

Building an email agent submodule at `/home/charles/email_agent/`.
This is the foundation layer — all other components depend on it.

The agent runs on a Jetson Orin Nano (Linux ARM64). It accesses a personal Gmail account
via the Gmail API using OAuth2 Desktop credentials. Credentials live in
`/home/charles/email_agent/credentials/`:
- `client_secret.json` — OAuth client (already downloaded by user)
- `token.json` — generated on first run, auto-refreshed thereafter

## Objective

Implement `gmail_client.py` — a clean async-friendly Gmail API wrapper with these methods:
- Fetch inbox (recent N emails, metadata + snippet)
- Fetch a single email (full body, decoded)
- Fetch sent mail (recent N emails, for style training)
- Search emails (Gmail query string)
- Send an email (to, subject, body)

Also implement `config.py` — Pydantic settings for the module.

## Files to Create

- `/home/charles/email_agent/gmail_client.py`
- `/home/charles/email_agent/config.py`
- `/home/charles/email_agent/__init__.py` (empty)
- `/home/charles/email_agent/requirements.txt`

## Implementation

### config.py

Use `pydantic-settings`. Fields:

```python
class EmailAgentConfig(BaseSettings):
    credentials_dir: str = "/home/charles/email_agent/credentials"
    client_secret_file: str = "client_secret.json"  # relative to credentials_dir
    token_file: str = "token.json"                   # relative to credentials_dir
    gmail_scopes: list[str] = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
    ]
    inbox_fetch_limit: int = 20
    sent_fetch_limit: int = 100
    haiku_model: str = "claude-haiku-4-5-20251001"
    sonnet_model: str = "claude-sonnet-4-6"

    model_config = SettingsConfigDict(env_prefix="EMAIL_AGENT_")
```

### gmail_client.py

Use `google-auth`, `google-auth-oauthlib`, `google-api-python-client`.

The Gmail API is synchronous. Wrap calls in `asyncio.get_event_loop().run_in_executor(None, ...)`
so they don't block the async bot event loop.

Implement `GmailClient` class:

```python
class GmailClient:
    def __init__(self, config: EmailAgentConfig): ...

    def _authenticate(self) -> None:
        """Load or refresh OAuth token. Run once at startup."""
        # Load token.json if it exists
        # If expired, refresh automatically
        # If missing, run InstalledAppFlow (opens browser for first-time auth)
        # Save refreshed token back to token.json

    async def fetch_inbox(self, n: int = 20) -> list[dict]:
        """Return list of dicts: {id, thread_id, subject, sender, date, snippet}"""

    async def fetch_email(self, message_id: str) -> dict:
        """Return full email: {id, subject, sender, date, body (plain text)}"""
        # Decode base64url body. Prefer text/plain over text/html.
        # If multipart, walk parts to find text/plain.

    async def fetch_sent(self, n: int = 100) -> list[dict]:
        """Return sent emails: {id, subject, recipient, date, body}"""
        # Use label filter: labelIds=['SENT']
        # Fetch full body for each (needed for style engine)

    async def search(self, query: str, n: int = 10) -> list[dict]:
        """Gmail search query (e.g. 'from:john subject:contract').
        Return same format as fetch_inbox."""

    async def send_email(self, to: str, subject: str, body: str) -> str:
        """Send plain text email. Return message ID."""
        # Build RFC 2822 message using email.mime.text.MIMEText
        # Encode as base64url
        # Call users.messages.send
```

**Error handling:**
- If `client_secret.json` not found: raise `FileNotFoundError` with helpful message
- If API call fails: raise with status code and Gmail error message
- Log all API calls at DEBUG level

### requirements.txt

```
google-auth>=2.28.0
google-auth-oauthlib>=1.2.0
google-api-python-client>=2.120.0
pydantic>=2.0.0
pydantic-settings>=2.0.0
```

## Acceptance Criteria

Manual test (run from `/home/charles/email_agent/`):

```python
import asyncio
from gmail_client import GmailClient
from config import EmailAgentConfig

async def test():
    cfg = EmailAgentConfig()
    client = GmailClient(cfg)
    client._authenticate()  # should open browser if first run, then save token.json

    inbox = await client.fetch_inbox(n=5)
    print(f"Inbox: {len(inbox)} emails")
    print(inbox[0])  # should show subject, sender, snippet, date

    sent = await client.fetch_sent(n=3)
    print(f"Sent: {len(sent)} emails")
    print(sent[0].keys())  # should include 'body'

asyncio.run(test())
```

Expected: no exceptions, prints email metadata, bodies decoded (not base64).

## Completion Report
<!-- qwen fills this in when done -->
_Status: Not started_
