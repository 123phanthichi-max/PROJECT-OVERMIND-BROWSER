"""Background task and human-approval service for the authenticated HTTP API."""
from __future__ import annotations

import asyncio
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .browser_worker import BrowserWorker
from .cognition import FramePerceptionLoop, PerformanceMonitor
from .llm import router_from_env
from .models import ActionReceipt, BrowserSnapshot
from .orchestrator import AgentOrchestrator
from .session import TaskSession
from .tracking import VisualEntityTracker


def _snapshot_json(snapshot: BrowserSnapshot | None) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    return {
        "url": snapshot.url, "title": snapshot.title,
        "dom_fingerprint": snapshot.dom_fingerprint,
        "frame_count": snapshot.frame_count,
        "captured_at": snapshot.captured_at.isoformat(),
    }


def _receipt_json(receipt: ActionReceipt) -> dict[str, Any]:
    return {
        "action": receipt.action, "status": receipt.status.value,
        "action_completed": receipt.action_completed,
        "effect_verified": receipt.effect_verified,
        "reason": receipt.reason, "before": _snapshot_json(receipt.before),
        "after": _snapshot_json(receipt.after), "action_id": receipt.action_id,
    }


class _BrowserFacade:
    """Async orchestrator facade that keeps Playwright on its owner thread."""

    def __init__(self, worker: BrowserWorker) -> None:
        self.worker = worker

    async def snapshot(self) -> BrowserSnapshot:
        return await asyncio.to_thread(self.worker.call, "agent_snapshot", timeout=8)

    async def screenshot(self) -> bytes:
        # Prefer the newest frame from the continuous capture loop. Fall back to
        # an on-demand screenshot if streaming has not produced a fresh frame yet.
        frame = await asyncio.to_thread(self.worker.fresh_frame, 500.0)
        if frame is not None:
            return frame
        return await asyncio.to_thread(self.worker.call, "agent_screenshot", timeout=8)

    async def navigate(self, url: str) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_navigate", {"url": url}, timeout=25
        )

    async def click(self, selector: str) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_click", {"selector": selector}, timeout=12
        )

    async def type_text(self, selector: str, text: str) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_type", {"selector": selector, "text": text}, timeout=12
        )

    async def scroll(self, direction: str, amount: int) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_scroll",
            {"direction": direction, "amount": amount}, timeout=12
        )

    async def key_press(self, key: str) -> ActionReceipt:
        return await asyncio.to_thread(self.worker.call, "agent_key_press", {"key": key}, timeout=8)

    async def key_down(self, key: str, hold_ms: int) -> ActionReceipt:
        return await asyncio.to_thread(self.worker.call, "agent_key_down",
            {"key": key, "hold_ms": hold_ms}, timeout=8)

    async def key_up(self, key: str) -> ActionReceipt:
        return await asyncio.to_thread(self.worker.call, "agent_key_up", {"key": key}, timeout=8)

    async def key_sequence(self, steps: list[dict[str, Any]]) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_key_sequence", {"steps": steps}, timeout=12
        )

    async def canvas_click(self, x: float, y: float) -> ActionReceipt:
        return await asyncio.to_thread(
            self.worker.call, "agent_canvas_click", {"x": x, "y": y}, timeout=8
        )


@dataclass
class _Approval:
    approval_id: str
    task_id: str
    action: str
    arguments: dict[str, Any]
    description: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    event: threading.Event = field(default_factory=threading.Event)
    decision: bool | None = None


class AgentService:
    """Runs one task at a time and exposes explicit approval decisions."""

    def __init__(self, browser: BrowserWorker, *, approval_timeout: int = 120) -> None:
        self.browser = browser
        self.approval_timeout = approval_timeout
        self._lock = threading.RLock()
        self._task: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._approvals: dict[str, _Approval] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session: TaskSession | None = None
        self.performance = PerformanceMonitor()
        self.visual_tracker = VisualEntityTracker()

    def start(self, task: str) -> dict[str, Any]:
        with self._lock:
            if self._task and self._task["status"] == "running":
                raise RuntimeError("An agent task is already running.")
            task_id = secrets.token_urlsafe(12)
            self.performance.increment("tasks_started")
            self._task = {
                "task_id": task_id, "task": task, "status": "running",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "steps": [], "final_message": "", "reason": None, "session_state": "ready",
                "provider": None, "model": None, "telemetry": {},
            }
            self._thread = threading.Thread(
                target=self._run_task, args=(task_id, task),
                name="overmind-agent-task", daemon=True,
            )
            self._thread.start()
            return self._public_task()

    def _run_task(self, task_id: str, task: str) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        session = TaskSession()
        with self._lock:
            self._loop, self._session = loop, session
        stream_subscribed = False
        perception_loop: FramePerceptionLoop | None = None
        try:
            # Keep Chromium's latest-frame feed alive for the duration of this
            # agent task so vision turns consume recent frames rather than
            # repeatedly requesting isolated screenshots.
            self.visual_tracker.reset()
            self.browser.subscribe_stream()
            stream_subscribed = True
            perception_loop = FramePerceptionLoop(
                self.browser, self.performance, tracker=self.visual_tracker)
            perception_loop.start()

            async def execute():
                router = router_from_env()
                facade = _BrowserFacade(self.browser)

                async def request_approval(action: str, arguments: Mapping[str, Any]) -> bool:
                    approval_id = secrets.token_urlsafe(10)
                    item = _Approval(
                        approval_id=approval_id, task_id=task_id, action=action,
                        arguments=dict(arguments),
                        description=f"Agent requests browser action: {action}",
                    )
                    with self._lock:
                        self._approvals[approval_id] = item
                    approved = await asyncio.to_thread(item.event.wait, self.approval_timeout)
                    with self._lock:
                        self._approvals.pop(approval_id, None)
                    return bool(approved and item.decision is True)

                return await AgentOrchestrator(
                    router, facade, approval=request_approval, session=session,
                    performance=self.performance,
                    visual_tracker=self.visual_tracker,
                ).run(task)

            result = loop.run_until_complete(execute())
            with self._lock:
                if self._task and self._task["task_id"] == task_id:
                    self.performance.increment("tasks_completed" if result.status == "completed" else "tasks_not_completed")
                    self._task.update(
                        status=result.status, updated_at=datetime.now(timezone.utc).isoformat(),
                        steps=[_receipt_json(receipt) for receipt in result.steps],
                        final_message=result.final_message, reason=result.reason,
                        session_state=result.session_state, telemetry=dict(result.telemetry),
                    )
        except Exception as exc:
            with self._lock:
                if self._task and self._task["task_id"] == task_id:
                    self.performance.increment("tasks_failed")
                    self._task.update(
                        status="failed", updated_at=datetime.now(timezone.utc).isoformat(),
                        reason=f"{type(exc).__name__}: {str(exc)[:300]}",
                        session_state=session.state.value,
                    )
        finally:
            if perception_loop is not None:
                perception_loop.stop()
            if stream_subscribed:
                self.browser.unsubscribe_stream()
            with self._lock:
                self._loop = None
                self._session = None
            loop.close()
    def _public_task(self) -> dict[str, Any]:
        if not self._task:
            return {"status": "idle"}
        return {key: value for key, value in self._task.items()}

    def performance_status(self) -> dict[str, Any]:
        return self.performance.as_dict()

    def status(self) -> dict[str, Any]:
        with self._lock:
            task = self._public_task()
            if self._session is not None:
                task["session_state"] = self._session.state.value
            task["pending_approvals"] = [
                {
                    "approval_id": item.approval_id, "task_id": item.task_id,
                    "action": item.action, "arguments": item.arguments,
                    "description": item.description, "created_at": item.created_at,
                }
                for item in self._approvals.values()
            ]
            return task

    def decide(self, approval_id: str, approved: bool) -> dict[str, Any]:
        with self._lock:
            item = self._approvals.get(approval_id)
            if item is None:
                raise KeyError("Approval request not found or expired.")
            if item.event.is_set():
                raise RuntimeError("Approval request has already been decided.")
            item.decision = bool(approved)
            item.event.set()
            return {"approval_id": approval_id, "decision": "approved" if approved else "denied"}

    def control(self, action: str) -> dict[str, Any]:
        if action not in {"pause", "resume", "cancel"}:
            raise ValueError("Action must be pause, resume or cancel.")
        with self._lock:
            loop, session = self._loop, self._session
            task = self._task
            if loop is None or session is None or not task or task["status"] != "running":
                raise RuntimeError("No active agent task.")
            coroutine = {"pause": session.pause, "resume": session.resume,
                         "cancel": session.cancel}[action]()
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
        future.result(timeout=5)
        with self._lock:
            if self._task:
                self._task["session_state"] = session.state.value
                self._task["updated_at"] = datetime.now(timezone.utc).isoformat()
            return {"status": "ok", "action": action, "session_state": session.state.value}