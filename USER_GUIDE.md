# Email Agent — User Guide

## What This Does

The email agent lets you manage your Gmail through Telegram. You can:

- Check your inbox and get a prioritized summary
- Search for specific emails
- Compose new emails in your personal writing style
- Review, revise, and approve drafts before they're sent

It runs on your Jetson Orin Nano as part of the `remote_bot` system.

---

## Safety Guarantees

This system has **5 layers of protection** preventing it from doing anything destructive:

| Layer | Protection | How It Works |
|-------|-----------|--------------|
| 1. Google OAuth | Only `gmail.readonly` + `gmail.send` scopes | Google's API will **reject** any delete/trash/modify call, regardless of what code tries to do |
| 2. Config validation | Dangerous scopes blocked at startup | If anyone changes the config to add `gmail.modify` or similar, the system **refuses to start** |
| 3. Code structure | No delete/modify methods exist | `GmailClient` has no methods for deletion. An init-time assertion **crashes the process** if one is ever added |
| 4. LLM prompts | System prompts forbid destructive actions | Every prompt explicitly tells the AI it cannot delete, trash, archive, or modify emails |
| 5. Telegram auth | Only your Telegram account works | Every handler checks `TELEGRAM_USER_ID` — all other users are silently ignored |

**The agent cannot:**
- Delete any email (impossible at every layer)
- Trash or archive any email
- Modify labels or read/unread status
- Send an email without your explicit `/send` command
- Take instructions from email senders (prompt injection protection)
- Accept commands from anyone except your Telegram account

**The agent can:**
- Read your inbox (up to 20 most recent)
- Search your email
- Read full email bodies
- Draft new emails (stored locally until you approve)
- Send emails you've explicitly approved

---

## Starting the System

### Prerequisites

1. **Google OAuth credentials** already set up (see `GOOGLE_CLOUD_SETUP.md`)
2. **Environment variables** configured in `~/remote_bot/.env`:
   ```
   TELEGRAM_BOT_TOKEN=your-bot-token
   TELEGRAM_USER_ID=your-telegram-user-id
   ANTHROPIC_API_KEY=your-anthropic-key
   ```

### First-Time Setup

The first time you use an email command, the agent will need to authenticate with Google. Everything happens through Telegram — no terminal access needed:

1. Start the bot: `cd ~/remote_bot && python3 bot.py`
2. Send any email-related message in Telegram (e.g., "check my inbox")
3. The bot will reply with a Google authorization link
4. Open that link in a browser on any device (phone, laptop, etc.)
5. Sign in with the Gmail account you want to use and click "Allow"
6. Google will show you an authorization code — copy it
7. Send it back in Telegram as: `/auth THE_CODE_YOU_COPIED`
8. The bot will confirm "Gmail authenticated successfully!"

After this, a token is saved locally at `~/email_agent/credentials/token.json` and you won't need to authenticate again (it auto-refreshes).

### Regular Startup

```bash
cd ~/remote_bot
python3 bot.py
```

Or if you have it set up as a systemd service, it starts automatically on boot.

---

## How to Use It

All interaction happens through your Telegram chat with the bot. The triage router automatically detects email-related messages and routes them to the email agent.

### Check Your Inbox

Just ask naturally:

```
check my inbox
any new emails?
what emails do I have?
```

You'll get a summary grouped by urgency:
- **URGENT / ACTION REQUIRED** — needs a response today
- **FYI** — worth knowing about
- **NOISE** — newsletters/marketing (just a count)

### Search for Emails

```
search for the invoice from Acme Corp
find that email about the quarterly review
show me messages about the project proposal
```

### Compose an Email

```
draft an email to sarah@example.com about rescheduling our Thursday meeting
write to john@company.com — let him know the deployment went well
compose a message to the team about Friday's offsite
```

The agent will:
1. Look at your previously sent emails to learn your writing style
2. Generate a draft that sounds like you
3. Show you the draft with the recipient, subject, and body

You'll see something like:

```
Draft ready:

To: sarah@example.com
Subject: Thursday meeting — reschedule

Hey Sarah,

Quick heads up — I need to move our Thursday sync. Would Friday
at 2pm work instead? Same agenda.

Thanks,
Charles

---
Reply /send to send, or /revise followed by your feedback to edit.
```

### Revise a Draft

If the draft isn't quite right:

```
/revise make it more formal
/revise change the time to 3pm and add that we'll have the report ready
/revise shorter, more casual tone
```

You can revise as many times as you want. Each revision keeps your writing style.

### Send a Draft

When you're happy with the draft:

```
/send
```

That's it. The email is sent and the draft is cleared.

### Refresh Style Data

If you want to update the writing style examples (e.g., after sending several emails manually):

```
sync my email style
resync sent mail
```

This fetches your latest 100 sent emails for style reference.

---

## Limits and Safeguards

| Safeguard | Default | Configurable? |
|-----------|---------|---------------|
| Rate limit | 10 requests per minute | Yes (`EMAIL_AGENT_RATE_LIMIT_PER_MINUTE`) |
| Max message length | 2000 characters | Yes (`EMAIL_AGENT_MAX_PROMPT_LENGTH`) |
| Max revision feedback | 1000 characters | Yes (`EMAIL_AGENT_MAX_FEEDBACK_LENGTH`) |
| Draft expiration | 24 hours | Yes (`EMAIL_AGENT_DRAFT_TTL_HOURS`) |
| Style example snippet size | 200 characters | Yes (`EMAIL_AGENT_STYLE_EXAMPLE_BODY_LIMIT`) |
| Inbox fetch count | 20 emails | Yes (`EMAIL_AGENT_INBOX_FETCH_LIMIT`) |

If you hit the rate limit, just wait a moment and try again.

Drafts expire after 24 hours. If you come back the next day and try `/send`, you'll be asked to compose a new draft.

---

## Troubleshooting

**"Gmail setup required"**
Run the OAuth flow — see "First-Time Setup" above.

**"Gmail authentication failed"**
Your token may have expired and can't auto-refresh. Delete `~/email_agent/credentials/token.json` and re-authenticate.

**"Invalid recipient address"**
The AI couldn't extract a valid email address from your request. Use `/revise` to fix it:
```
/revise change the recipient to alice@example.com
```

**"No pending draft"**
Either you haven't composed a draft yet, or it expired (24h). Compose a new one.

**"You're sending requests too quickly"**
You've hit the rate limit (10/min). Wait a moment.

**"Message too long"**
Keep your message under 2000 characters.

---

## Running Tests

To verify all safety systems:

```bash
cd ~/email_agent
python3 -m pytest tests/ -v
```

The `test_safety.py` suite specifically validates:
- Dangerous OAuth scopes are rejected at startup
- No delete/modify methods exist on the Gmail client
- Adding a delete method crashes the system
- Email sending only happens through the `/send` approval path

---

## File Locations

| File | Purpose |
|------|---------|
| `~/email_agent/` | All agent code |
| `~/email_agent/credentials/token.json` | Your Gmail OAuth token (auto-generated) |
| `~/email_agent/credentials/client_secret.json` | Google OAuth app credentials |
| `~/email_agent/email_agent.db` | Local SQLite database (sent email cache + drafts) |
| `~/remote_bot/bot.py` | Telegram bot entry point |
| `~/remote_bot/.env` | Environment variables |
