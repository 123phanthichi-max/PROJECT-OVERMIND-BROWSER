"""Cooperative pause/resume/cancel state machine for long-running browser tasks."""

from __future__ import annotations
import asyncio
from enum import StrEnum

class SessionState(StrEnum):
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"

class SessionCancelled(RuntimeError):
    pass

class TaskSession:
    """Pause is cooperative: callers must await checkpoint() between actions."""

    _TERMINAL = {SessionState.CANCELLED, SessionState.COMPLETED, SessionState.FAILED}

    def __init__(self) -> None:
        self._state = SessionState.READY
        self._condition = asyncio.Condition()

    @property
    def state(self) -> SessionState:
        return self._state

    async def start(self) -> None:
        async with self._condition:
            if self._state is not SessionState.READY:
                raise RuntimeError(f"Cannot start from {self._state}.")
            self._state = SessionState.RUNNING
            self._condition.notify_all()

    async def pause(self) -> None:
        async with self._condition:
            if self._state is not SessionState.RUNNING:
                raise RuntimeError(f"Cannot pause from {self._state}.")
            self._state = SessionState.PAUSED
            self._condition.notify_all()

    async def resume(self) -> None:
        async with self._condition:
            if self._state is not SessionState.PAUSED:
                raise RuntimeError(f"Cannot resume from {self._state}.")
            self._state = SessionState.RUNNING
            self._condition.notify_all()

    async def cancel(self) -> None:
        async with self._condition:
            if self._state in self._TERMINAL:
                return
            self._state = SessionState.CANCELLED
            self._condition.notify_all()

    async def finish(self, *, success: bool) -> None:
        async with self._condition:
            if self._state not in {SessionState.RUNNING, SessionState.PAUSED}:
                raise RuntimeError(f"Cannot finish from {self._state}.")
            self._state = SessionState.COMPLETED if success else SessionState.FAILED
            self._condition.notify_all()

    async def checkpoint(self) -> None:
        async with self._condition:
            while self._state is SessionState.PAUSED:
                await self._condition.wait()
            if self._state is SessionState.CANCELLED:
                raise SessionCancelled("Browser task was cancelled.")
            if self._state is not SessionState.RUNNING:
                raise RuntimeError(f"Task is not running: {self._state}.")
