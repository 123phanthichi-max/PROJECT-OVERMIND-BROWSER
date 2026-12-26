from __future__ import annotations
import pytest
from overmind_browser.budget import ActionBudget, BudgetExceeded
from overmind_browser.models import ActionStatus, BrowserSnapshot
from overmind_browser.policy import URLPolicy
from overmind_browser.reflex import LoopGuard
from overmind_browser.verification import verify_navigation

def test_budget_reserves_before_side_effect_and_caps_navigation() -> None:
    budget = ActionBudget(max_actions=2, max_navigations=1)
    budget.reserve(navigation=True)
    budget.reserve()
    with pytest.raises(BudgetExceeded):
        budget.reserve()
    assert budget.snapshot().actions_used == 2
    assert budget.snapshot().navigations_used == 1

def test_url_policy_rejects_non_http_and_unlisted_hosts() -> None:
    policy = URLPolicy(allowed_hosts={"example.com"})
    assert policy.check("https://example.com/path").allowed
    assert not policy.check("file:///etc/passwd").allowed
    assert not policy.check("https://other.example/path").allowed

def test_url_policy_detects_common_secret_patterns() -> None:
    assert not URLPolicy.scan_outbound_text("api_key=abc123").allowed
    assert URLPolicy.scan_outbound_text("hello world").allowed

def test_loop_guard_stops_repeated_action_in_same_state() -> None:
    guard = LoopGuard(history_size=5, repeat_limit=3)
    assert not guard.record("click", "#submit", "state-a").should_stop
    assert not guard.record("click", "#submit", "state-a").should_stop
    assert guard.record("click", "#submit", "state-a").should_stop
    guard.reset()
    assert not guard.record("click", "#submit", "state-a").should_stop

def test_navigation_verification_requires_expected_destination() -> None:
    before = BrowserSnapshot(url="about:blank")
    after = BrowserSnapshot(url="https://example.com/done")
    receipt = verify_navigation(before, after, "https://example.com/done")
    assert receipt.status is ActionStatus.VERIFIED
    assert receipt.success

def test_unexpected_navigation_is_not_reported_as_success() -> None:
    receipt = verify_navigation(
        BrowserSnapshot(url="about:blank"),
        BrowserSnapshot(url="https://example.com/login"),
        "https://example.com/dashboard",
    )
    assert receipt.status is ActionStatus.EXECUTED_UNVERIFIED
    assert not receipt.success
