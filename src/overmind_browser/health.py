"""Browser failure classification and bounded recovery recommendations."""

from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

class FailureKind(StrEnum):
    SELECTOR_TIMEOUT = "selector_timeout"
    NAVIGATION_TIMEOUT = "navigation_timeout"
    FRAME_DETACHED = "frame_detached"
    PAGE_CLOSED = "page_closed"
    BROWSER_DISCONNECTED = "browser_disconnected"
    TARGET_CRASHED = "target_crashed"
    UNKNOWN = "unknown"

@dataclass(frozen=True, slots=True)
class HealthDecision:
    kind: FailureKind
    consecutive_failures: int
    recycle_scope: str | None
    should_pause: bool

class BrowserHealthMonitor:
    def __init__(self, *, recycle_after: int = 3) -> None:
        if recycle_after < 1:
            raise ValueError("recycle_after must be at least 1.")
        self.recycle_after = recycle_after
        self._consecutive = 0

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive

    @staticmethod
    def classify(error: BaseException) -> FailureKind:
        name = type(error).__name__.lower()
        message = str(error).lower()
        if "timeout" in name or "timeout" in message:
            return FailureKind.NAVIGATION_TIMEOUT if "navigation" in message else FailureKind.SELECTOR_TIMEOUT
        if "detached" in message or "frame was detached" in message:
            return FailureKind.FRAME_DETACHED
        if "target crashed" in message or "crashed" in name:
            return FailureKind.TARGET_CRASHED
        if "browser has been closed" in message or "disconnected" in message:
            return FailureKind.BROWSER_DISCONNECTED
        if "page is closed" in message or "closed" in name:
            return FailureKind.PAGE_CLOSED
        return FailureKind.UNKNOWN

    def record_failure(self, error: BaseException) -> HealthDecision:
        kind = self.classify(error)
        self._consecutive += 1
        scope = {
            FailureKind.FRAME_DETACHED: "frame",
            FailureKind.PAGE_CLOSED: "page",
            FailureKind.SELECTOR_TIMEOUT: None,
            FailureKind.NAVIGATION_TIMEOUT: None,
            FailureKind.TARGET_CRASHED: "page",
            FailureKind.BROWSER_DISCONNECTED: "browser",
            FailureKind.UNKNOWN: None,
        }[kind]
        pause = kind in {FailureKind.BROWSER_DISCONNECTED, FailureKind.TARGET_CRASHED} or self._consecutive >= self.recycle_after
        return HealthDecision(kind, self._consecutive, scope if pause else None, pause)

    def record_success(self) -> None:
        self._consecutive = 0
