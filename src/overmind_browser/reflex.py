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
