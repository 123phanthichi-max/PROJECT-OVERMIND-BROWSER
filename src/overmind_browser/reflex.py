"""Repeated-action detection and bounded recovery decisions."""

from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from hashlib import sha256

@dataclass(frozen=True, slots=True)
class ReflexDecision:
    should_stop: bool
    reason: str

class LoopGuard:
    def __init__(self, *, history_size: int = 12, repeat_limit: int = 3) -> None:
        if history_size < 1 or repeat_limit < 2 or repeat_limit > history_size:
            raise ValueError("Require history_size >= repeat_limit >= 2.")
        self._history: deque[str] = deque(maxlen=history_size)
        self.repeat_limit = repeat_limit

    @staticmethod
    def fingerprint(action: str, target: str, state: str = "") -> str:
        raw = "\0".join((action.strip().lower(), target.strip(), state))
        return sha256(raw.encode("utf-8")).hexdigest()

    def record(self, action: str, target: str, state: str = "") -> ReflexDecision:
        key = self.fingerprint(action, target, state)
        self._history.append(key)
        repeats = sum(item == key for item in self._history)
        if repeats >= self.repeat_limit:
            return ReflexDecision(True, f"Same action/state repeated {repeats} times.")
        return ReflexDecision(False, "Within repetition limit.")

    def reset(self) -> None:
        self._history.clear()


class FastDecision:
    """Cheap deterministic page-state classifier; it observes but never executes actions."""

    _ERROR_MARKERS = ("access denied", "403 forbidden", "404 not found", "500 internal server error",
                      "something went wrong", "application error", "page crashed")
    _LOADING_MARKERS = ("loading...", "please wait", "just a moment", "initializing")

    def __init__(self) -> None:
        self._last_fingerprint = ""

    def inspect(self, snapshot: object) -> dict[str, str | bool]:
        title = str(getattr(snapshot, "title", ""))
        page_text = str(getattr(snapshot, "page_text", ""))
        fingerprint = str(getattr(snapshot, "dom_fingerprint", ""))
        visible = (title + " " + page_text).lower()
        if any(marker in visible for marker in self._ERROR_MARKERS):
            state, reason = "error", "A common page error marker is visible."
        elif any(marker in visible for marker in self._LOADING_MARKERS):
            state, reason = "loading", "The page appears to still be loading."
        elif not visible.strip():
            state, reason = "blank", "No visible title or page text was observed."
        elif fingerprint and fingerprint == self._last_fingerprint:
            state, reason = "stable", "The visible DOM fingerprint has not changed."
        else:
            state, reason = "changed", "The visible page state differs from the previous observation."
        changed = bool(fingerprint and fingerprint != self._last_fingerprint)
        if fingerprint:
            self._last_fingerprint = fingerprint
        return {"state": state, "changed": changed, "reason": reason}
