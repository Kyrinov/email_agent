import os
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_ALLOWED_SCOPES = frozenset({
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
})

# Scopes that would allow deletion or modification — NEVER permit these.
_DANGEROUS_SCOPES = frozenset({
    "https://www.googleapis.com/auth/gmail.modify",
    "https://mail.google.com/",
    "https://www.googleapis.com/auth/gmail.labels",
    "https://www.googleapis.com/auth/gmail.insert",
})


class EmailAgentConfig(BaseSettings):
    credentials_dir: str = "/home/charles/email_agent/credentials"
    client_secret_file: str = "client_secret.json"
    token_file: str = "token.json"
    db_path: str = "/home/charles/email_agent/email_agent.db"
    gmail_scopes: list[str] = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
    ]
    inbox_fetch_limit: int = 20
    sent_fetch_limit: int = 100
    haiku_model: str = "claude-haiku-4-5-20251001"
    sonnet_model: str = "claude-sonnet-4-6"

    # User identity — used for email sign-offs
    user_name: str = "Charles"
    user_full_name: str = "Charles Humphrey"

    # Safety guardrails
    max_prompt_length: int = 2000
    max_feedback_length: int = 1000
    max_email_body_length: int = 50000
    draft_ttl_hours: int = 24
    rate_limit_per_minute: int = 10
    style_example_body_limit: int = 200

    model_config = SettingsConfigDict(env_prefix="EMAIL_AGENT_")

    @model_validator(mode="after")
    def _enforce_safe_scopes(self) -> "EmailAgentConfig":
        """Hardcoded safety check — reject any scope that allows email deletion."""
        for scope in self.gmail_scopes:
            if scope in _DANGEROUS_SCOPES:
                raise ValueError(
                    f"SAFETY VIOLATION: Gmail scope '{scope}' is forbidden. "
                    "This agent must NEVER have permission to delete or modify emails."
                )
            if scope not in _ALLOWED_SCOPES:
                raise ValueError(
                    f"SAFETY VIOLATION: Gmail scope '{scope}' is not recognised. "
                    f"Allowed scopes: {_ALLOWED_SCOPES}"
                )
        return self

    @property
    def client_secret_path(self) -> str:
        return os.path.join(self.credentials_dir, self.client_secret_file)

    @property
    def token_path(self) -> str:
        return os.path.join(self.credentials_dir, self.token_file)
