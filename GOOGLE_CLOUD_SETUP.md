# Google Cloud OAuth Setup

One-time manual setup. Takes ~10 minutes.

## Step 1 — Create a Google Cloud Project

1. Go to https://console.cloud.google.com
2. Click the project dropdown (top left) → **New Project**
3. Name it something like `email-agent` → **Create**
4. Wait for creation, then select the new project

## Step 2 — Enable the Gmail API

1. In the left sidebar: **APIs & Services → Library**
2. Search for **Gmail API**
3. Click it → **Enable**

## Step 3 — Configure OAuth Consent Screen

1. **APIs & Services → OAuth consent screen**
2. User Type: **External** → **Create**
3. Fill in:
   - App name: `Email Agent`
   - User support email: your Gmail address
   - Developer contact: your Gmail address
4. Click **Save and Continue** through Scopes (add nothing yet)
5. On **Test users**: add your Gmail address → **Save and Continue**
6. Back to dashboard

## Step 4 — Create OAuth Credentials

1. **APIs & Services → Credentials**
2. **+ Create Credentials → OAuth client ID**
3. Application type: **Desktop app**
4. Name: `email-agent-desktop` → **Create**
5. Click **Download JSON** on the confirmation dialog
6. Save the downloaded file as:
   ```
   /home/charles/email_agent/credentials/client_secret.json
   ```

## Step 5 — Verify

```bash
ls /home/charles/email_agent/credentials/
# Should show: client_secret.json
```

## After Setup

Tell Claude "Google Cloud setup done" and Task 001 will be unblocked.
The OAuth token (`token.json`) will be generated automatically on first run.
