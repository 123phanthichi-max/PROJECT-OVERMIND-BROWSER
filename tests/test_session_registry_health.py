from __future__ import annotations
import asyncio
import pytest
from overmind_browser.health import BrowserHealthMonitor, FailureKind
from overmind_browser.registry import BrowserRegistry
from overmind_browser.session import SessionCancelled, SessionState, TaskSession

@pytest.mark.asyncio
async def test_session_pause_resume_and_cancel_checkpoint() -> None:
    session = TaskSession()
    await session.start()
    await session.pause()
    assert session.state is SessionState.PAUSED
    await session.resume()
    await session.checkpoint()
    await session.cancel()
    with pytest.raises(SessionCancelled):
        await session.checkpoint()

@pytest.mark.asyncio
async def test_session_cannot_be_resumed_from_wrong_state() -> None:
    session = TaskSession()
    with pytest.raises(RuntimeError):
        await session.resume()

def test_health_monitor_classifies_and_escalates() -> None:
    monitor = BrowserHealthMonitor(recycle_after=2)
    first = monitor.record_failure(RuntimeError("frame was detached"))
    assert first.kind is FailureKind.FRAME_DETACHED
    assert not first.should_pause
    second = monitor.record_failure(RuntimeError("frame was detached"))
    assert second.should_pause
    monitor.record_success()
    assert monitor.consecutive_failures == 0

def test_registry_resolves_current_attached_frame_only() -> None:
    class Frame:
        def __init__(self, name: str, url: str, detached: bool = False) -> None:
            self.name, self.url, self.detached = name, url, detached
        def is_detached(self) -> bool:
            return self.detached
    class Page:
        def __init__(self) -> None:
            self.frames = [Frame("old", "https://old", True), Frame("main", "https://example.com")]
    registry = BrowserRegistry()
    page = Page()
    frame = registry.resolve_frame(page, url_contains="example.com")
    assert frame.name == "main"
    with pytest.raises(LookupError):
        registry.resolve_frame(page, name="old")
