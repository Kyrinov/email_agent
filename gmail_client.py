import asyncio
import base64
import logging
import os
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from email_config import EmailAgentConfig
from guardrails import validate_email_address

log = logging.getLogger(__name__)


class OAuthRequired(Exception):
    """Raised when Gmail OAuth is needed. Contains the authorization URL."""
    def __init__(self, auth_url: str):
        self.auth_url = auth_url
        super().__init__(f"OAuth required: {auth_url}")


def _decode_body(payload: dict) -> str:
    """Recursively extract plain text body from a Gmail message payload."""
    mime_type = payload.get("mimeType", "")

    if mime_type == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")

    if mime_type.startswith("multipart/"):
        for part in payload.get("parts", []):
            text = _decode_body(part)
            if text:
                return text

    return ""


def _parse_address_list(header_value: str) -> list[dict]:
    """Parse an email header like 'John Doe <john@example.com>, jane@example.com'
    into [{"display": "John Doe", "email": "john@example.com"}, ...]."""
    import email.utils
    results = []
    for display_name, addr in email.utils.getaddresses([header_value]):
        if addr:
            results.append({"display": display_name or addr.split("@")[0], "email": addr})
    return results


def _parse_headers(headers: list[dict]) -> dict:
    """Extract common headers into a flat dict."""
    result = {}
    for h in headers:
        name = h.get("name", "").lower()
        if name in ("subject", "from", "to", "date"):
            result[name] = h.get("value", "")
    return result


class GmailClient:
    """Gmail API wrapper — READ and SEND only.

    SAFETY POLICY (hardcoded, not configurable):
      - This client can ONLY read emails and send new emails.
      - It CANNOT delete, trash, archive, modify, or change labels on any email.
      - The OAuth scopes (gmail.readonly + gmail.send) enforce this at Google's API level.
      - The _assert_no_destructive_methods() check enforces this at the code level.
      - No method in this class accepts a message ID for mutation — only for reading.
    """

    # Methods that must NEVER exist on this class. Checked at init time.
    _FORBIDDEN_METHODS = frozenset({
        "delete_email", "delete_message", "trash_email", "trash_message",
        "archive_email", "archive_message", "modify_email", "modify_message",
        "modify_labels", "remove_label", "add_label", "mark_as_read",
        "mark_as_unread", "move_to_trash", "batch_delete", "batch_modify",
    })

    def __init__(self, config: EmailAgentConfig):
        self.config = config
        self._service = None
        self._pending_flow = None  # Holds the OAuth flow between URL generation and code exchange
        self._assert_no_destructive_methods()

    def _assert_no_destructive_methods(self) -> None:
        """Defense-in-depth: verify at init that no one has added delete/modify methods."""
        for name in self._FORBIDDEN_METHODS:
            if hasattr(self, name):
                raise RuntimeError(
                    f"SAFETY VIOLATION: GmailClient must not have method '{name}'. "
                    "This client is read-and-send only. Email deletion is forbidden."
                )

    def _assert_safe_scopes(self) -> None:
        """Verify OAuth scopes contain only readonly and send — never modify or full access."""
        allowed = {
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
        }
        for scope in self.config.gmail_scopes:
            if scope not in allowed:
                raise RuntimeError(
                    f"SAFETY VIOLATION: OAuth scope '{scope}' is not permitted. "
                    "Only gmail.readonly and gmail.send are allowed."
                )

    def _authenticate(self) -> None:
        """Load or refresh an existing OAuth token.

        If no token exists, raises OAuthRequired with the authorization URL.
        The caller must direct the user to that URL and then call
        complete_oauth() with the resulting code.
        """
        self._assert_safe_scopes()
        creds = None

        if os.path.exists(self.config.token_path):
            creds = Credentials.from_authorized_user_file(
                self.config.token_path, self.config.gmail_scopes
            )

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                log.info("Refreshing expired OAuth token...")
                creds.refresh(Request())
                self._save_token(creds)
            else:
                # No valid token — start the OAuth flow and let the caller
                # collect the auth code (via Telegram, not stdin).
                auth_url = self._get_auth_url()
                raise OAuthRequired(auth_url)

        self._service = build("gmail", "v1", credentials=creds)
        log.info("Gmail API authenticated.")

    def _get_auth_url(self) -> str:
        """Generate the OAuth authorization URL and store the flow for code exchange."""
        if not os.path.exists(self.config.client_secret_path):
            raise FileNotFoundError(
                f"client_secret.json not found at {self.config.client_secret_path}. "
                "Complete Google Cloud OAuth setup first."
            )
        flow = InstalledAppFlow.from_client_secrets_file(
            self.config.client_secret_path, self.config.gmail_scopes
        )
        flow.redirect_uri = "urn:ietf:wg:oauth:2.0:oob"
        auth_url, _ = flow.authorization_url(prompt="consent")
        # Keep the same flow instance so the PKCE code_verifier matches
        self._pending_flow = flow
        return auth_url

    def complete_oauth(self, code: str) -> None:
        """Complete the OAuth flow with an authorization code from the user."""
        self._assert_safe_scopes()
        if self._pending_flow is None:
            raise RuntimeError(
                "No pending OAuth flow. Send an email command first to get the auth link."
            )
        self._pending_flow.fetch_token(code=code)
        creds = self._pending_flow.credentials
        self._pending_flow = None
        self._save_token(creds)
        self._service = build("gmail", "v1", credentials=creds)
        log.info("Gmail API authenticated via Telegram OAuth flow.")

    def _save_token(self, creds: Credentials) -> None:
        """Save OAuth token with restrictive file permissions."""
        os.makedirs(self.config.credentials_dir, mode=0o700, exist_ok=True)
        with open(self.config.token_path, "w") as f:
            f.write(creds.to_json())
        os.chmod(self.config.token_path, 0o600)
        log.info("Token saved to %s", self.config.token_path)

    def _svc(self):
        if self._service is None:
            raise RuntimeError("Not authenticated. Call _authenticate() first.")
        return self._service

    async def _run(self, fn, *args, **kwargs):
        """Run a synchronous Gmail API call in a thread executor."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))

    async def fetch_inbox(self, n: int = 20) -> list[dict]:
        """Return list of recent inbox messages: {id, subject, sender, date, snippet}."""
        try:
            resp = await self._run(
                self._svc().users().messages().list(
                    userId="me", labelIds=["INBOX"], maxResults=n
                ).execute
            )
            messages = resp.get("messages", [])
            results = []
            for m in messages:
                meta = await self._run(
                    self._svc().users().messages().get(
                        userId="me", id=m["id"], format="metadata",
                        metadataHeaders=["Subject", "From", "Date"]
                    ).execute
                )
                headers = _parse_headers(meta.get("payload", {}).get("headers", []))
                results.append({
                    "id": m["id"],
                    "thread_id": m.get("threadId"),
                    "subject": headers.get("subject", "(no subject)"),
                    "sender": headers.get("from", ""),
                    "date": headers.get("date", ""),
                    "snippet": meta.get("snippet", ""),
                })
            log.debug("Fetched %d inbox messages", len(results))
            return results
        except HttpError as e:
            raise RuntimeError(f"Gmail API error fetching inbox: {e.status_code} {e.reason}") from e

    async def fetch_email(self, message_id: str) -> dict:
        """Return full email content: {id, subject, sender, date, body}."""
        try:
            msg = await self._run(
                self._svc().users().messages().get(
                    userId="me", id=message_id, format="full"
                ).execute
            )
            payload = msg.get("payload", {})
            headers = _parse_headers(payload.get("headers", []))
            body = _decode_body(payload)
            return {
                "id": message_id,
                "subject": headers.get("subject", "(no subject)"),
                "sender": headers.get("from", ""),
                "date": headers.get("date", ""),
                "body": body,
            }
        except HttpError as e:
            raise RuntimeError(f"Gmail API error fetching email {message_id}: {e.status_code} {e.reason}") from e

    async def fetch_sent(self, n: int = 100) -> list[dict]:
        """Return sent emails with full body: {id, subject, recipient, date, body}."""
        try:
            resp = await self._run(
                self._svc().users().messages().list(
                    userId="me", labelIds=["SENT"], maxResults=n
                ).execute
            )
            messages = resp.get("messages", [])
            results = []
            for m in messages:
                msg = await self._run(
                    self._svc().users().messages().get(
                        userId="me", id=m["id"], format="full"
                    ).execute
                )
                payload = msg.get("payload", {})
                headers = _parse_headers(payload.get("headers", []))
                body = _decode_body(payload)
                results.append({
                    "id": m["id"],
                    "subject": headers.get("subject", "(no subject)"),
                    "recipient": headers.get("to", ""),
                    "date": headers.get("date", ""),
                    "body": body,
                })
            log.debug("Fetched %d sent messages", len(results))
            return results
        except HttpError as e:
            raise RuntimeError(f"Gmail API error fetching sent mail: {e.status_code} {e.reason}") from e

    async def search(self, query: str, n: int = 10) -> list[dict]:
        """Search Gmail using a query string. Returns same format as fetch_inbox."""
        try:
            resp = await self._run(
                self._svc().users().messages().list(
                    userId="me", q=query, maxResults=n
                ).execute
            )
            messages = resp.get("messages", [])
            results = []
            for m in messages:
                meta = await self._run(
                    self._svc().users().messages().get(
                        userId="me", id=m["id"], format="metadata",
                        metadataHeaders=["Subject", "From", "Date"]
                    ).execute
                )
                headers = _parse_headers(meta.get("payload", {}).get("headers", []))
                results.append({
                    "id": m["id"],
                    "thread_id": m.get("threadId"),
                    "subject": headers.get("subject", "(no subject)"),
                    "sender": headers.get("from", ""),
                    "date": headers.get("date", ""),
                    "snippet": meta.get("snippet", ""),
                })
            return results
        except HttpError as e:
            raise RuntimeError(f"Gmail API error searching '{query}': {e.status_code} {e.reason}") from e

    async def find_contacts(self, name: str, n: int = 20) -> list[dict]:
        """Search inbox and sent mail for email addresses matching a name.
        Returns list of {name, email, source} dicts, deduplicated by email."""
        # Search both directions: emails from and to this person
        query = f"{name}"
        try:
            resp = await self._run(
                self._svc().users().messages().list(
                    userId="me", q=query, maxResults=n
                ).execute
            )
            messages = resp.get("messages", [])
            contacts: dict[str, dict] = {}  # email -> {name, email, source}
            for m in messages:
                meta = await self._run(
                    self._svc().users().messages().get(
                        userId="me", id=m["id"], format="metadata",
                        metadataHeaders=["From", "To"]
                    ).execute
                )
                headers = meta.get("payload", {}).get("headers", [])
                for h in headers:
                    hname = h.get("name", "").lower()
                    hval = h.get("value", "")
                    if hname in ("from", "to"):
                        for entry in _parse_address_list(hval):
                            addr = entry["email"].lower()
                            # Skip own address
                            if addr == "me" or not addr:
                                continue
                            if name.lower() in entry.get("display", "").lower() or \
                               name.lower() in addr:
                                if addr not in contacts:
                                    contacts[addr] = {
                                        "name": entry.get("display", ""),
                                        "email": addr,
                                        "source": hname,
                                    }
            return list(contacts.values())
        except HttpError as e:
            raise RuntimeError(f"Gmail API error searching contacts: {e.status_code} {e.reason}") from e

    async def send_email(self, to: str, subject: str, body: str) -> str:
        """Send a plain text email. Returns the sent message ID."""
        if not validate_email_address(to):
            raise ValueError(f"Invalid recipient email address: {to}")
        try:
            msg = MIMEText(body)
            msg["to"] = to
            msg["subject"] = subject
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
            sent = await self._run(
                self._svc().users().messages().send(
                    userId="me", body={"raw": raw}
                ).execute
            )
            log.info("Email sent to %s, message ID: %s", to, sent.get("id"))
            return sent.get("id", "")
        except HttpError as e:
            raise RuntimeError(f"Gmail API error sending to {to}: {e.status_code} {e.reason}") from e
