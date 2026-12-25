"""Post-action verification helpers."""

from __future__ import annotations
from .models import ActionReceipt, ActionStatus, BrowserSnapshot

def verify_navigation(before: BrowserSnapshot, after: BrowserSnapshot, expected_url: str) -> ActionReceipt:
    target = expected_url.rstrip("/")
    actual = after.url.rstrip("/")
    verified = actual == target or actual.startswith(target + "#")
    return ActionReceipt(
        action="navigate",
        status=ActionStatus.VERIFIED if verified else ActionStatus.EXECUTED_UNVERIFIED,
        action_completed=True,
        effect_verified=verified,
        before=before,
        after=after,
        reason=None if verified else f"Navigation did not reach expected URL: {expected_url}",
    )

def executed_unverified(action: str, before: BrowserSnapshot, after: BrowserSnapshot) -> ActionReceipt:
    return ActionReceipt(
        action=action, status=ActionStatus.EXECUTED_UNVERIFIED,
        action_completed=True, effect_verified=False, before=before, after=after,
        reason="Browser command returned, but the intended page effect was not independently verified.",
    )
