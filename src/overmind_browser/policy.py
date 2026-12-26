"""Deterministic pre-action policy. This is a scope guard, not a network security boundary."""

from __future__ import annotations
from dataclasses import dataclass
from urllib.parse import urlsplit

@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    reason: str

class URLPolicy:
    def __init__(self, *, allowed_hosts: set[str] | None = None, blocked_hosts: set[str] | None = None) -> None:
        self.allowed_hosts = {h.lower().rstrip(".") for h in (allowed_hosts or set())}
        self.blocked_hosts = {h.lower().rstrip(".") for h in (blocked_hosts or set())}

    def check(self, url: str) -> PolicyDecision:
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                return PolicyDecision(False, "Only absolute HTTP(S) URLs are allowed.")
            host = parsed.hostname.lower().rstrip(".")
        except ValueError:
            return PolicyDecision(False, "Malformed URL.")
        if host in self.blocked_hosts:
            return PolicyDecision(False, f"Host is blocked: {host}")
        if self.allowed_hosts and host not in self.allowed_hosts:
            return PolicyDecision(False, f"Host is outside the allowlist: {host}")
        return PolicyDecision(True, "URL passed the agent-navigation policy.")

    @staticmethod
    def scan_outbound_text(value: str) -> PolicyDecision:
        """Conservative signal detector; never treat this as comprehensive DLP."""
        import re
        patterns = (
            r"\b\d{3}-\d{2}-\d{4}\b",
            r"\b\d{16}\b",
            r"(?i)\b(api[_-]?key|access[_-]?token|password)\s*[:=]\s*\S+",
        )
        if any(re.search(pattern, value) for pattern in patterns):
            return PolicyDecision(False, "Potential sensitive data detected; require human review.")
        return PolicyDecision(True, "No known sensitive-data pattern detected.")
