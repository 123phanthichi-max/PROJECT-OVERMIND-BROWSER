from __future__ import annotations

import asyncio
import threading

import pytest

from overmind_browser.agent_service import AgentService, _BrowserFacade
from overmind_browser.session import SessionState, TaskSession


@pytest.mark.asyncio
async def test_agent_service_controls_session_from_http_thread():
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def run_loop():
        asyncio.set_event_loop(loop)
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run_loop, daemon=True)
    thread.start()
    ready.wait(timeout=2)
    session = TaskSession()
    asyncio.run_coroutine_threadsafe(session.start(), loop).result(timeout=2)

    service = AgentService(browser=object())
    service._loop = loop
    service._session = session
    service._task = {"status": "running", "task_id": "test"}

    try:
        assert service.control("pause")["session_state"] == SessionState.PAUSED.value
        assert service.control("resume")["session_state"] == SessionState.RUNNING.value
        assert service.control("cancel")["session_state"] == SessionState.CANCELLED.value
        assert service.status()["session_state"] == SessionState.CANCELLED.value
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2)
        loop.close()


def test_agent_service_rejects_unknown_control_action():
    service = AgentService(browser=object())
    with pytest.raises(ValueError, match="pause, resume or cancel"):
        service.control("restart")

@pytest.mark.asyncio
async def test_browser_facade_uses_fresh_live_frame_without_new_screenshot():
    class Worker:
        def fresh_frame(self, max_age_ms):
            assert max_age_ms == 500.0
            return b"latest-live-jpeg"
        def call(self, *args, **kwargs):
            raise AssertionError("A fresh live frame should avoid an on-demand screenshot.")

    assert await _BrowserFacade(Worker()).screenshot() == b"latest-live-jpeg"


@pytest.mark.asyncio
async def test_browser_facade_falls_back_when_live_frame_is_stale():
    class Worker:
        def fresh_frame(self, max_age_ms):
            return None
        def call(self, name, timeout):
            assert name == "agent_screenshot"
            return b"fallback-jpeg"

    assert await _BrowserFacade(Worker()).screenshot() == b"fallback-jpeg"
