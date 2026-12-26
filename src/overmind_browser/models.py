"""Shared immutable data contracts. An executed action is not automatically a success."""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

class ActionStatus(StrEnum):
    BLOCKED = "blocked"
    FAILED = "failed"
    EXECUTED_UNVERIFIED = "executed_unverified"
    VERIFIED = "verified"

@dataclass(frozen=True, slots=True)
class BrowserSnapshot:
    url: str
    title: str = ""
    dom_fingerprint: str = ""
    active_tab_id: str | None = None
    frame_count: int = 0
    captured_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    page_text: str = ""

@dataclass(frozen=True, slots=True)
class ActionReceipt:
    action: str
    status: ActionStatus
    action_completed: bool
    effect_verified: bool
    before: BrowserSnapshot | None = None
    after: BrowserSnapshot | None = None
    reason: str | None = None
    action_id: str = field(default_factory=lambda: str(uuid4()))
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        """Only verified effects count as success."""
        return self.status is ActionStatus.VERIFIED and self.action_completed and self.effect_verified
