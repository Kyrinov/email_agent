"""Shared safety guardrails for the email agent."""

import logging
import re
import time
from collections import defaultdict

log = logging.getLogger(__name__)

# Simple email validation — intentionally strict to avoid edge-case exploits
_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


def validate_email_address(addr: str) -> str | None:
    """Return the address if valid, or None if invalid."""
    addr = addr.strip()
    if _EMAIL_RE.match(addr):
        return addr
    return None


def sanitize_error(e: Exception) -> str:
    """Return a user-safe error message without leaking internals."""
    msg = str(e)
    # Strip API keys, file paths, or stack traces
    if "api" in msg.lower() or "token" in msg.lower() or "credential" in msg.lower():
        return "A service error occurred. Please try again later."
    if len(msg) > 200:
        return "An unexpected error occurred. Please try again."
    return msg


class RateLimiter:
    """Simple per-chat sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int = 60):
        self._max = max_requests
        self._window = window_seconds
        self._hits: dict[int, list[float]] = defaultdict(list)

    def check(self, chat_id: int) -> bool:
        """Return True if the request is allowed."""
        now = time.monotonic()
        window_start = now - self._window
        hits = self._hits[chat_id]
        # Prune old entries
        self._hits[chat_id] = [t for t in hits if t > window_start]
        if len(self._hits[chat_id]) >= self._max:
            return False
        self._hits[chat_id].append(now)
        return True
