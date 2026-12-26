from __future__ import annotations

from types import SimpleNamespace

from overmind_browser.cognition import (
    ActionPredictor, AgentRole, MultiAgentCoordinator, PerformanceMonitor,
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
