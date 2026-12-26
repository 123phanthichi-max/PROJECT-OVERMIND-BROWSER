"""Thread-safe per-session action and navigation budgets."""

from __future__ import annotations
from dataclasses import dataclass
from threading import Lock

class BudgetExceeded(RuntimeError):
    pass

@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    actions_used: int
    navigations_used: int
    max_actions: int
    max_navigations: int

class ActionBudget:
    def __init__(self, max_actions: int = 80, max_navigations: int = 12) -> None:
        if max_actions < 1 or max_navigations < 0:
            raise ValueError("Budgets must be positive (navigation budget may be zero).")
        self.max_actions = max_actions
        self.max_navigations = max_navigations
        self._actions = 0
        self._navigations = 0
        self._lock = Lock()

    def reserve(self, *, navigation: bool = False) -> BudgetSnapshot:
        """Atomically reserve capacity before a browser side effect starts."""
        with self._lock:
            if self._actions >= self.max_actions:
                raise BudgetExceeded("Action budget exhausted.")
            if navigation and self._navigations >= self.max_navigations:
                raise BudgetExceeded("Navigation budget exhausted.")
            self._actions += 1
            if navigation:
                self._navigations += 1
            return self.snapshot_unlocked()

    def snapshot_unlocked(self) -> BudgetSnapshot:
        return BudgetSnapshot(self._actions, self._navigations, self.max_actions, self.max_navigations)

    def snapshot(self) -> BudgetSnapshot:
        with self._lock:
            return self.snapshot_unlocked()
