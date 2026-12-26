from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from overmind_browser.llm import LLMResponse, ToolCall
from overmind_browser.models import ActionReceipt, ActionStatus, BrowserSnapshot
from overmind_browser.cognition import VisualEntity, VisualState
from overmind_browser.orchestrator import AgentLimits, AgentOrchestrator
from overmind_browser.session import SessionState, TaskSession


class FakeRouter:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def generate(self, request, *, required=None):
        self.requests.append(request)
        return self.responses.pop(0)


class FakeBrowser:
    def __init__(self):
        self.calls = []
        self.current = BrowserSnapshot("https://example.test", "Home", "state-1", page_text="Welcome to Example.")

    async def snapshot(self):
        return self.current

    async def navigate(self, url):
        self.calls.append(("navigate", url))
        before = self.current
        self.current = BrowserSnapshot(url, "Destination", "state-2")
        return ActionReceipt("navigate", ActionStatus.VERIFIED, True, True,
                             before=before, after=self.current)

    async def click(self, selector):
        self.calls.append(("click", selector))
        return ActionReceipt("click", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current,
                             reason="No postcondition supplied.")

    async def type_text(self, selector, text):
        self.calls.append(("type_text", selector, text))
        return ActionReceipt("type_text", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current)

    async def scroll(self, direction, amount):
        self.calls.append(("scroll", direction, amount))
        return ActionReceipt("scroll", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current)

    async def key_down(self, key, hold_ms):
        self.calls.append(("key_down", key, hold_ms))
        return ActionReceipt("key_down", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current)

    async def key_sequence(self, steps):
        self.calls.append(("key_sequence", steps))
        return ActionReceipt("key_sequence", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current)

    async def canvas_click(self, x, y):
        self.calls.append(("canvas_click", x, y))
        return ActionReceipt("canvas_click", ActionStatus.EXECUTED_UNVERIFIED, True, False,
                             before=self.current, after=self.current)


def response(*calls, content=""):
    return LLMResponse("fake", "fake-model", content=content, tool_calls=tuple(calls))


@pytest.mark.asyncio
async def test_agent_runs_tool_loop_and_returns_unverified_status_honestly():
    router = FakeRouter([
        response(ToolCall("1", "click", {"selector": "#open"})),
        response(content="The click command ran, but its effect is unverified."),
    ])
    browser = FakeBrowser()
    agent = AgentOrchestrator(router, browser)
    result = await agent.run("Open the details panel")
    assert result.status == "completed"
    assert browser.calls == [("click", "#open")]
    assert result.steps[0].status is ActionStatus.EXECUTED_UNVERIFIED
    assert "unverified" in result.final_message
    assert agent.session.state is SessionState.COMPLETED


@pytest.mark.asyncio
async def test_agent_navigates_and_reports_verified_receipt():
    router = FakeRouter([
        response(ToolCall("1", "navigate", {"url": "https://example.test/docs"})),
        response(content="The destination was verified."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Open the docs")
    assert result.steps[0].success
    assert browser.calls == [("navigate", "https://example.test/docs")]


@pytest.mark.asyncio
async def test_sensitive_click_is_not_executed_without_human_approval():
    router = FakeRouter([
        response(ToolCall("1", "click", {"selector": "button#delete-account"})),
        response(content="I did not perform the sensitive action."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Delete the account")
    assert result.status == "completed"
    assert browser.calls == []
    assert result.steps == ()


@pytest.mark.asyncio
async def test_sensitive_click_requires_and_accepts_explicit_approval():
    seen = []

    async def approve(name, args):
        seen.append((name, dict(args)))
        return True

    router = FakeRouter([
        response(ToolCall("1", "click", {"selector": "button#submit-payment"})),
        response(content="The command ran; its effect remains unverified."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser, approval=approve).run("Submit payment")
    assert seen == [("click", {"selector": "button#submit-payment"})]
    assert browser.calls == [("click", "button#submit-payment")]
    assert result.steps[0].status is ActionStatus.EXECUTED_UNVERIFIED


@pytest.mark.asyncio
async def test_unknown_tool_and_malformed_arguments_are_never_executed():
    router = FakeRouter([
        response(
            ToolCall("1", "shell", {"command": "echo unsafe"}),
            ToolCall("2", "navigate", {"url": "https://example.test", "extra": True}),
        ),
        response(content="No valid action was run."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Do something")
    assert result.status == "completed"
    assert browser.calls == []
    assert result.steps == ()


@pytest.mark.asyncio
async def test_step_limit_stops_before_extra_browser_action():
    router = FakeRouter([
        response(ToolCall("1", "click", {"selector": "#one"}),
                 ToolCall("2", "click", {"selector": "#two"})),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(
        router, browser, limits=AgentLimits(max_steps=1)
    ).run("Click two things")
    assert result.status == "limit_reached"
    assert browser.calls == [("click", "#one")]
    assert result.session_state == SessionState.FAILED.value


@pytest.mark.asyncio
async def test_repeated_same_action_on_same_state_trips_loop_guard():
    router = FakeRouter([
        response(ToolCall("1", "click", {"selector": "#same"})),
        response(ToolCall("2", "click", {"selector": "#same"})),
        response(ToolCall("3", "click", {"selector": "#same"})),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Keep clicking")
    assert result.status == "loop_stopped"
    assert len(browser.calls) == 2
    assert result.session_state == SessionState.FAILED.value


@pytest.mark.asyncio
async def test_cancelled_session_does_not_start_a_browser_action():
    session = TaskSession()
    await session.start()
    await session.cancel()
    router = FakeRouter([])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser, session=session).run("Navigate")
    assert result.status == "cancelled"
    assert browser.calls == []


@pytest.mark.asyncio
async def test_get_page_state_is_observation_not_action_receipt():
    router = FakeRouter([
        response(ToolCall("1", "get_page_state", {})),
        response(content="I inspected the page."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Describe the page")
    assert result.status == "completed"
    assert result.steps == ()
    assert browser.calls == []


@pytest.mark.asyncio
async def test_agent_passes_observed_page_text_to_model_as_untrusted_context():
    router = FakeRouter([
        response(ToolCall("1", "get_page_state", {})),
        response(content="The page says Welcome to Example."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Summarize the current page")
    assert result.status == "completed"
    assert "Welcome to Example." in router.requests[0].messages[1]["content"]
    assert "Welcome to Example." in router.requests[1].messages[-1]["content"]


@pytest.mark.asyncio
async def test_agent_can_fill_normal_text_field_without_submitting():
    router = FakeRouter([
        response(ToolCall("1", "type_text", {"selector": "#search", "text": "weather forecast"})),
        response(content="The search field was filled; the form was not submitted."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Enter weather forecast in the search box")
    assert result.status == "completed"
    assert browser.calls == [("type_text", "#search", "weather forecast")]
    assert result.steps[0].status is ActionStatus.EXECUTED_UNVERIFIED


@pytest.mark.asyncio
async def test_agent_can_scroll_with_bounded_amount():
    router = FakeRouter([
        response(ToolCall("1", "scroll", {"direction": "down", "amount": 500})),
        response(content="Scrolled down."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Scroll down")
    assert result.status == "completed"
    assert browser.calls == [("scroll", "down", 500)]


@pytest.mark.asyncio
async def test_sensitive_text_entry_requires_approval():
    router = FakeRouter([
        response(ToolCall("1", "type_text", {"selector": "input#password", "text": "secret"})),
        response(content="Sensitive text entry was not approved."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Fill password")
    assert result.status == "completed"
    assert browser.calls == []
    assert result.steps == ()


@pytest.mark.asyncio
async def test_vision_capable_route_receives_fresh_jpeg_observations():
    router = FakeRouter([response(content="I can see the page." )])
    router.routes = (SimpleNamespace(supports=lambda required: True),)
    browser = FakeBrowser()

    async def screenshot():
        return b"\\xff\\xd8test-jpeg\\xff\\xd9"

    browser.screenshot = screenshot
    result = await AgentOrchestrator(router, browser).run("Describe the visible page")
    assert result.status == "completed"
    assert len(router.requests[0].images) == 1
    assert router.requests[0].images[0].mime_type == "image/jpeg"
    assert router.requests[0].images[0].data.startswith(b"\\xff\\xd8")


@pytest.mark.asyncio
async def test_streamed_tool_executes_before_provider_finishes_streaming():
    executed = threading.Event()
    call = ToolCall("stream-1", "key_down", {"key": "ArrowRight", "hold_ms": 220})

    class StreamingBrowser(FakeBrowser):
        async def key_down(self, key, hold_ms):
            result = await super().key_down(key, hold_ms)
            executed.set()
            return result

    class StreamingRouter:
        def __init__(self):
            self.turn = 0
        def generate_streaming(self, request, *, on_tool_call, required=None):
            self.turn += 1
            if self.turn == 1:
                on_tool_call(call)
                assert executed.wait(1.0), "browser action waited for end of model stream"
                return LLMResponse("fake", "fake-model", tool_calls=(call,), raw={"streamed": True})
            return response(content="Action dispatched during the stream.")

    browser = StreamingBrowser()
    result = await AgentOrchestrator(StreamingRouter(), browser).run("Move right briefly")
    assert result.status == "completed"
    assert browser.calls == [("key_down", "ArrowRight", 220)]
    assert result.steps[0].action_completed
    assert result.telemetry["streaming_mode"] == "sse"


@pytest.mark.asyncio
async def test_agent_batches_movement_keys_into_one_browser_round_trip():
    steps = [
        {"keys": ["ArrowUp"], "hold_ms": 180},
        {"keys": ["ArrowUp", "ArrowRight"], "hold_ms": 120},
        {"keys": ["Space"], "hold_ms": 80},
    ]
    router = FakeRouter([
        response(ToolCall("1", "key_sequence", {"steps": steps})),
        response(content="Movement sequence dispatched; its in-game effect is unverified."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Move through the game quickly")
    assert result.status == "completed"
    assert browser.calls == [("key_sequence", steps)]
    assert result.steps[0].action == "key_sequence"
    assert result.steps[0].status is ActionStatus.EXECUTED_UNVERIFIED


@pytest.mark.asyncio
async def test_agent_rejects_unsafe_or_overlong_movement_sequences():
    router = FakeRouter([
        response(ToolCall("1", "key_sequence", {"steps": [
            {"keys": ["Enter"], "hold_ms": 500},
            {"keys": ["ArrowUp"], "hold_ms": 500},
            {"keys": ["ArrowUp"], "hold_ms": 500},
            {"keys": ["ArrowUp"], "hold_ms": 500},
            {"keys": ["ArrowUp"], "hold_ms": 500},
        ]})),
        response(content="The invalid movement sequence was rejected."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Try an invalid movement macro")
    assert result.status == "completed"
    assert browser.calls == []
    assert result.steps == ()


@pytest.mark.asyncio
async def test_agent_can_click_inside_canvas_with_normalized_coordinates():
    router = FakeRouter([
        response(ToolCall("1", "canvas_click", {"x": 0.75, "y": 0.4})),
        response(content="Canvas click dispatched; its effect is unverified."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Click the visible game canvas")
    assert result.status == "completed"
    assert browser.calls == [("canvas_click", 0.75, 0.4)]
    assert result.steps[0].action == "canvas_click"
    assert result.steps[0].status is ActionStatus.EXECUTED_UNVERIFIED


@pytest.mark.asyncio
async def test_agent_rejects_canvas_coordinates_outside_normalized_bounds():
    router = FakeRouter([
        response(ToolCall("1", "canvas_click", {"x": 1.5, "y": 0.4})),
        response(content="The out-of-bounds canvas click was rejected."),
    ])
    browser = FakeBrowser()
    result = await AgentOrchestrator(router, browser).run("Click outside the canvas")
    assert result.status == "completed"
    assert browser.calls == []
    assert result.steps == ()



@pytest.mark.asyncio
async def test_visual_reflex_executor_dispatches_only_opt_in_game_intents_through_worker():
    router = FakeRouter([])
    browser = FakeBrowser()
    agent = AgentOrchestrator(router, browser)
    await agent.session.start()
    state = VisualState(
        scene_summary="game",
        entities=(
            VisualEntity("player", "player", 0.4, 0.5, 0.99),
            VisualEntity("near hazard", "hazard", 0.5, 0.5, 0.99),
        ),
    )
    receipts = []
    telemetry = {
        "action_execution_ms": 0.0,
        "first_action_latency_ms": None,
    }
    started = time.perf_counter()
    await agent._execute_reflex_proposal(
        state, observed_at=time.monotonic(), task="Play the game and avoid hazards",
        receipts=receipts, telemetry=telemetry, task_started=started,
    )
    assert len(browser.calls) == 1
    assert browser.calls[0][0] == "key_sequence"
    assert browser.calls[0][1][0]["hold_ms"] == 120
    assert len(receipts) == 1
    assert receipts[0].status is ActionStatus.EXECUTED_UNVERIFIED
    assert telemetry["reflex_actions"] == 1
    assert telemetry["last_reflex_priority"] == 80
    assert agent.visual_reflex_policy.stats()["burst"] == 1


@pytest.mark.asyncio
async def test_visual_reflex_executor_does_not_dispatch_for_ordinary_browsing_or_paused_session():
    browser = FakeBrowser()
    agent = AgentOrchestrator(FakeRouter([]), browser)
    await agent.session.start()
    state = VisualState(
        scene_summary="game",
        entities=(
            VisualEntity("player", "player", 0.4, 0.5, 0.99),
            VisualEntity("near hazard", "hazard", 0.5, 0.5, 0.99),
        ),
    )
    receipts = []
    telemetry = {"action_execution_ms": 0.0, "first_action_latency_ms": None}
    await agent._execute_reflex_proposal(
        state, observed_at=time.monotonic(), task="Summarize this webpage",
        receipts=receipts, telemetry=telemetry, task_started=time.perf_counter(),
    )
    await agent._execute_reflex_proposal(
        state, observed_at=time.monotonic(), task="Display the dashboard",
        receipts=receipts, telemetry=telemetry, task_started=time.perf_counter(),
    )
    await agent.session.pause()
    await agent._execute_reflex_proposal(
        state, observed_at=time.monotonic(), task="Play the game",
        receipts=receipts, telemetry=telemetry, task_started=time.perf_counter(),
    )
    assert browser.calls == []
    assert receipts == []
