# Email Agent — Architecture

## Overview

A Gmail subagent integrated into `remote_bot`. You interact via Telegram in natural language.
The agent reads your inbox, composes emails in your voice using your sent mail as style reference,
and always requires your approval before sending.

---

## System Diagram

```
Telegram
   │
   ▼
remote_bot/bot.py  (triage router)
   │
   ├── "email-agent" backend
   │        │
   │        ▼
   │   email_agent/agent.py  (EmailAgent dispatcher)
   │        │
   │        ├── gmail_client.py   ─── Gmail API (OAuth2)
   │        ├── store.py          ─── SQLite (cache + pending drafts)
   │        ├── style_engine.py   ─── Style context from sent mail
   │        ├── summariser.py     ─── Claude Haiku (inbox triage)
   │        └── composer.py       ─── Claude Sonnet (drafting in your voice)
   │
   └── /send, /revise commands  (approval flow in bot.py)
```

---

## Core Flows

### 1. Inbox Check
> "What emails do I have?" / "Check my inbox" / "Any urgent emails?"

```
gmail_client.fetch_inbox(n=20)
  → summariser.summarise(emails)          [Haiku — fast, cheap]
    → categorised summary (Urgent / Action / FYI / Noise)
      → Telegram message
```

### 2. Compose & Approve
> "Draft an email to Sarah about the Q1 review"

```
style_engine.get_style_context(topic, recipient)
  → fetch 5–8 most relevant sent emails from SQLite as few-shot examples
    → composer.draft(intent, style_context)    [Sonnet — quality matters]
      → store.save_pending_draft(chat_id, draft)
        → Telegram: show draft + "Reply /send to send or /revise <feedback>"

/send  → gmail_client.send(draft)  →  "Sent."
/revise <feedback>  → composer.revise(draft, feedback)  →  show new draft
```

### 3. Read a Specific Email
> "Show me that email from John about the contract"

```
gmail_client.search(query)
  → return formatted email body to Telegram
```

### 4. Style Sync (first run + periodic)
> Runs once on setup, refreshable on demand

```
gmail_client.fetch_sent(n=100)
  → store.upsert_sent_emails(emails)
    → style_engine ready
```

---

## File Structure

```
email_agent/
├── __init__.py
├── agent.py           # EmailAgent — main dispatcher, called by remote_bot
├── gmail_client.py    # Gmail API wrapper (read, search, send, fetch sent)
├── store.py           # SQLite: email cache + pending drafts table
├── style_engine.py    # Selects best sent-mail examples for style context
├── summariser.py      # Haiku-powered inbox categorisation + summary
├── composer.py        # Sonnet-powered draft composition in user's voice
├── config.py          # Pydantic settings (credentials path, scopes, model names)
├── credentials/       # OAuth token + client_secret.json (gitignored)
└── requirements.txt
```

---

## Integration Points in remote_bot

| File | Change |
|------|--------|
| `triage.py` | Add `"email-agent"` as valid backend; add routing rules (email/gmail/inbox/compose/draft/send mail) |
| `backends.py` | Add `run_email_agent(prompt, chat_id, work_dir)` |
| `bot.py` | Add `/send` and `/revise` command handlers; route `"email-agent"` backend in `_execute_and_respond` |

---

## Delegation Plan

| Task | Component | Who | Rationale |
|------|-----------|-----|-----------|
| T001 | `gmail_client.py` + OAuth setup | **qwen** | Pure implementation, well-defined API |
| T002 | `store.py` SQLite schema + CRUD | **qwen** | Boilerplate |
| T003 | `style_engine.py` | **qwen** | Retrieval logic, no LLM calls |
| T004 | `summariser.py` | **qwen** (code) + **me** (prompts) | Prompt quality matters |
| T005 | `composer.py` | **qwen** (code) + **me** (prompts) | Prompt quality critical |
| T006 | `agent.py` dispatcher | **qwen** | Wiring logic |
| T007 | `remote_bot` integration | **qwen** + **me** QA | Touches existing system |
| T008 | OAuth security review | **me** | Non-delegatable |
| T009 | End-to-end test | **me** | QA sign-off |

---

## Key Design Decisions

**Draft approval is mandatory.** No email is ever sent without explicit `/send` from you.
Pending drafts are stored in SQLite keyed by `chat_id` — one pending draft per session.

**Style engine uses few-shot examples, not embeddings.** 100 sent emails fit easily in Sonnet's
context. Selecting by keyword/topic match (simple TF-IDF or substring) is sufficient.
No vector DB needed — avoids complexity, no extra dependencies.

**Haiku for reads, Sonnet for writes.** Inbox summary is cheap repetitive work → Haiku.
Composing in your voice is quality-sensitive → Sonnet. qwen handles anything with
no email content (setup, boilerplate, plumbing).

**OAuth tokens stored locally.** `credentials/token.json` is gitignored. Client secret loaded
from env var or `credentials/client_secret.json`. Token auto-refreshes via `google-auth` library.

---

## Gmail API Scopes Required

```
https://www.googleapis.com/auth/gmail.readonly
https://www.googleapis.com/auth/gmail.send
```

No broader scopes. Compose-only (no delete, no label management).

---

## Prerequisites (before first task)

1. Google Cloud project with Gmail API enabled
2. OAuth 2.0 Desktop credentials downloaded as `client_secret.json`
3. Run OAuth flow once locally to generate `token.json`
4. `GMAIL_CREDENTIALS_DIR` env var pointing to `credentials/` directory

---

## Task Execution Order

```
T001 (gmail_client) → T002 (store) → T003 (style_engine)
                                    ↓
T004 (summariser) ──────────────── T005 (composer)
                   ↘              ↙
                    T006 (agent.py)
                         ↓
                    T007 (remote_bot integration)
                         ↓
                    T008 (security review)  →  T009 (e2e test)
```
