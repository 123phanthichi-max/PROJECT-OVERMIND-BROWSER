from __future__ import annotations

from types import SimpleNamespace

from overmind_browser.cognition import (
    ActionPredictor, AgentRole, FramePerceptionLoop, MultiAgentCoordinator, PerformanceMonitor, VisualStateExtractor,
    RoleOutput, SelfEvaluator, VisualMemory, VisualReactionEngine,
)
from overmind_browser.models import ActionReceipt, ActionStatus, BrowserSnapshot


def test_performance_monitor_keeps_bounded_latency_and_token_totals():
    monitor = PerformanceMonitor(sample_limit=2)
    for value in (10, 20, 30):
        monitor.observe_latency("model", value)
    monitor.add_tokens(input_tokens=7, output_tokens=3)
    data = monitor.as_dict()
    assert data["latency_ms"]["model"]["samples"] == 2
    assert data["latency_ms"]["model"]["last"] == 30
    assert data["tokens"] == {"input": 7, "output": 3}


def test_visual_reaction_emits_on_change_but_not_on_repeated_frame():
    engine = VisualReactionEngine(cooldown_ms=0)
    page = BrowserSnapshot("https://example.test", "Home", "one", page_text="Welcome")
    first = engine.observe(page, b"frame-one")
    second = engine.observe(page, b"frame-one")
    assert first.changed is True
    assert second.changed is False
    assert second.reason == "No meaningful change detected."


def test_visual_reaction_marks_urgent_page_state():
    engine = VisualReactionEngine(cooldown_ms=0)
    page = BrowserSnapshot("https://example.test", "Error", "two",
                           page_text="Application error")
    result = engine.observe(page)
    assert result.priority == "urgent"
    assert result.changed is True


def test_action_predictor_returns_only_verified_consistent_suggestions():
    predictor = ActionPredictor(minimum_confidence=0.66)
    predictor.record("state-a", "click", "#continue", verified=True)
    predictor.record("state-a", "click", "#continue", verified=True)
    predictor.record("state-a", "scroll", "down", verified=True)
    predictor.record("state-a", "click", "#danger", verified=False)
    prediction = predictor.predict("state-a")
    assert prediction is not None
    assert prediction.action == "click"
    assert prediction.target == "#continue"
    assert prediction.requires_model_confirmation is True
    assert predictor.predict("unknown") is None


def test_visual_memory_redacts_secrets_and_bounds_history():
    memory = VisualMemory(capacity=2, ttl_seconds=60)
    memory.remember("page", "API_KEY=super-secret")
    memory.remember("page", "second")
    memory.remember("page", "third")
    recent = memory.recent()
    assert len(recent) == 2
    assert "super-secret" not in " ".join(item.summary for item in recent)


def test_multi_agent_coordinator_runs_roles_and_sorts_outputs():
    coordinator = MultiAgentCoordinator({
        AgentRole.PLANNER: lambda task, obs: RoleOutput(AgentRole.PLANNER, "plan"),
        AgentRole.OBSERVER: lambda task, obs: RoleOutput(AgentRole.OBSERVER, "observed"),
    })
    results = coordinator.analyze("inspect page", {"url": "https://example.test"})
    assert [item.role for item in results] == [AgentRole.OBSERVER, AgentRole.PLANNER]


def test_self_evaluator_never_promotes_unverified_receipt():
    receipt = ActionReceipt("click", ActionStatus.EXECUTED_UNVERIFIED, True, False)
    result = SelfEvaluator.evaluate(receipt, SimpleNamespace())
    assert result.status == "needs_review"
    assert result.verified is False


def test_self_evaluator_accepts_explicit_verified_receipt():
    receipt = ActionReceipt("navigate", ActionStatus.VERIFIED, True, True)
    result = SelfEvaluator.evaluate(receipt)
    assert result.status == "success"
    assert result.verified is True


def test_visual_reaction_exposes_session_counters_and_reset():
    engine = VisualReactionEngine(cooldown_ms=0)
    page_a = BrowserSnapshot("https://example.test", "Home", "a", page_text="Welcome")
    page_b = BrowserSnapshot("https://example.test", "Error", "b",
                             page_text="Application error")
    engine.observe(page_a)
    engine.observe(page_a)
    engine.observe(page_b)
    assert engine.stats() == {
        "observations": 3,
        "changes": 2,
        "urgent": 1,
        "emitted": 2,
        "stable_observations": 1,
    }
    engine.reset()
    assert engine.stats() == {
        "observations": 0,
        "changes": 0,
        "urgent": 0,
        "emitted": 0,
        "stable_observations": 0,
    }


def test_visual_state_extractor_parses_bounded_unverified_observation():
    extractor = VisualStateExtractor()
    state = extractor._parse(
        '{"scene_summary":"Arena","entities":[{"label":"player","category":"character",'
        '"x":0.4,"y":0.7,"confidence":0.9},{"label":"bad","x":2,"y":-1,'
        '"confidence":4}],"objectives":["collect item"],"hazards":["nearby obstacle"]}',
        "local", "vision-model",
    )
    assert state is not None
    data = state.as_dict()
    assert data["entities"][0]["x"] == 0.4
    assert data["entities"][1]["x"] is None
    assert data["entities"][1]["y"] is None
    assert data["entities"][1]["confidence"] == 1.0
    assert data["is_verified"] is False
    assert data["objectives"] == ["collect item"]


def test_visual_state_extractor_calls_only_on_changed_frames_and_within_budget():
    from types import SimpleNamespace
    from overmind_browser.llm import LLMResponse

    class Route:
        def supports(self, required):
            return True

    class Router:
        routes = (Route(),)
        def __init__(self):
            self.calls = 0
        def generate(self, request, required):
            self.calls += 1
            assert request.images
            return LLMResponse("local", "vision", content='{"scene_summary":"test"}')

    router = Router()
    extractor = VisualStateExtractor(min_interval_seconds=0, max_calls=2)
    first = extractor.extract(router, b"frame-1")
    assert first is not None and first.scene_summary == "test"
    assert extractor.extract(router, b"frame-1") is None
    assert extractor.extract(router, b"frame-2") is not None
    assert extractor.extract(router, b"frame-3") is None
    assert router.calls == 2
    assert extractor.stats() == {"calls": 2, "max_calls": 2, "has_state": 1}


def test_visual_state_extractor_skips_when_no_vision_route():
    class Route:
        def supports(self, required):
            return False
    class Router:
        routes = (Route(),)
    extractor = VisualStateExtractor(min_interval_seconds=0)
    assert extractor.extract(Router(), b"frame") is None
    assert extractor.stats()["calls"] == 0


def test_frame_perception_loop_observes_new_frames_without_model_calls():
    import threading
    import time

    class Worker:
        def __init__(self):
            self.frames = [(1, b"frame-a", time.monotonic()),
                           (2, b"frame-b", time.monotonic())]
            self.lock = threading.Lock()

        def latest_frame(self):
            return b"", 0, 0.0

        def wait_for_frame(self, after_sequence, timeout):
            with self.lock:
                for item in self.frames:
                    if item[0] > after_sequence:
                        self.frames.remove(item)
                        return item
            time.sleep(min(timeout, 0.01))
            return None

    worker = Worker()
    monitor = PerformanceMonitor()
    loop = FramePerceptionLoop(worker, monitor, wait_timeout=0.01)
    loop.start()
    deadline = time.monotonic() + 1
    while monitor.as_dict()["counters"].get("perception_frames", 0) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    loop.stop()
    counters = monitor.as_dict()["counters"]
    assert counters["perception_frames"] == 2
    assert counters["perception_frame_changes"] == 2
    assert counters.get("perception_loop_errors", 0) == 0


def test_frame_perception_loop_rejects_stale_frames():
    import time

    class Worker:
        def __init__(self):
            self.sent = False

        def latest_frame(self):
            return b"", 0, 0.0

        def wait_for_frame(self, after_sequence, timeout):
            if self.sent:
                time.sleep(min(timeout, 0.01))
                return None
            self.sent = True
            return 1, b"stale-frame", time.monotonic() - 2

    monitor = PerformanceMonitor()
    loop = FramePerceptionLoop(Worker(), monitor, max_frame_age_ms=100, wait_timeout=0.01)
    loop.start()
    deadline = time.monotonic() + 1
    while monitor.as_dict()["counters"].get("perception_frame_stale", 0) < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    loop.stop()
    counters = monitor.as_dict()["counters"]
    assert counters["perception_frame_stale"] == 1
    assert counters.get("perception_frames", 0) == 0



def _reflex_state(*, player=(0.4, 0.5, 0.99), hazard=(0.5, 0.5, 0.99)):
    from overmind_browser.cognition import VisualEntity, VisualState
    return VisualState(
        scene_summary="game",
        entities=(
            VisualEntity("player", "player", player[0], player[1], player[2]),
            VisualEntity("near obstacle", "hazard", hazard[0], hazard[1], hazard[2]),
        ),
    )


def test_visual_reflex_proposes_short_escape_but_never_executes():
    from overmind_browser.cognition import VisualReflexPolicy
    policy = VisualReflexPolicy()
    proposal = policy.propose(_reflex_state(), observed_at=10.0, now=10.1)
    assert proposal is not None
    assert proposal.action == "key_sequence"
    assert proposal.args == {"steps": [{"keys": ["ArrowLeft"], "hold_ms": 120}]}
    assert proposal.priority == 80
    assert proposal.expires_at == 10.45
    assert policy.stats()["burst"] == 0


def test_visual_reflex_rejects_stale_low_confidence_and_paused_states():
    from overmind_browser.cognition import VisualReflexPolicy
    policy = VisualReflexPolicy()
    assert policy.propose(_reflex_state(), observed_at=1.0, now=2.0) is None
    assert policy.propose(_reflex_state(player=(0.4, 0.5, 0.5)), observed_at=10, now=10.1) is None
    assert policy.propose(_reflex_state(), observed_at=10, now=10.1, manual_paused=True) is None


def test_visual_reflex_requires_nearby_hazard_and_validates_burst_cooldown():
    from overmind_browser.cognition import VisualReflexPolicy
    policy = VisualReflexPolicy(max_burst=2, cooldown_seconds=0.5)
    assert policy.propose(_reflex_state(hazard=(0.9, 0.9, 0.99)),
                          observed_at=10, now=10.1) is None
    first = policy.propose(_reflex_state(), observed_at=10, now=10.1)
    assert first is not None
    policy.record_dispatched(dispatched_at=10.1)
    assert policy.propose(_reflex_state(), observed_at=10.2, now=10.2) is None
    second = policy.propose(_reflex_state(), observed_at=10.7, now=10.7)
    assert second is not None
    policy.record_dispatched(dispatched_at=10.7)
    assert policy.propose(_reflex_state(), observed_at=11.3, now=11.3) is None
    policy.reset_burst()
    assert policy.propose(_reflex_state(), observed_at=11.3, now=11.3) is not None
