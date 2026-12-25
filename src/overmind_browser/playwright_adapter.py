"""Optional Playwright adapter. Install the browser extra to use it."""

from __future__ import annotations
from typing import Any
from .budget import ActionBudget
from .models import ActionReceipt, ActionStatus, BrowserSnapshot
from .policy import URLPolicy
from .verification import executed_unverified, verify_navigation

class PlaywrightAdapter:
    """Thin adapter: policy and budget checks happen before side effects."""

    def __init__(self, page: Any, *, budget: ActionBudget, policy: URLPolicy) -> None:
        self.page = page
        self.budget = budget
        self.policy = policy

    async def snapshot(self) -> BrowserSnapshot:
        from hashlib import sha256
        try:
            body = await self.page.locator("body").inner_text(timeout=1500)
        except Exception:
            body = ""
        fingerprint = sha256(body[:12000].encode("utf-8")).hexdigest() if body else ""
        frames = getattr(self.page, "frames", [])
        return BrowserSnapshot(
            url=str(self.page.url), title=await self.page.title(),
            dom_fingerprint=fingerprint, frame_count=len(frames), page_text=body[:12000],
        )

    async def navigate(self, url: str, *, timeout_ms: int = 15000) -> ActionReceipt:
        decision = self.policy.check(url)
        if not decision.allowed:
            return ActionReceipt(
                action="navigate", status=ActionStatus.BLOCKED, action_completed=False,
                effect_verified=False, reason=decision.reason,
            )
        self.budget.reserve(navigation=True)
        before = await self.snapshot()
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            after = await self.snapshot()
            return verify_navigation(before, after, url)
        except Exception as exc:
            after = await self.snapshot()
            return ActionReceipt(
                action="navigate", status=ActionStatus.FAILED, action_completed=False,
                effect_verified=False, before=before, after=after,
                reason=f"{type(exc).__name__}: {exc}",
            )

    async def click(self, selector: str, *, timeout_ms: int = 8000) -> ActionReceipt:
        self.budget.reserve()
        before = await self.snapshot()
        try:
            await self.page.locator(selector).click(timeout=timeout_ms)
            after = await self.snapshot()
            return executed_unverified("click", before, after)
        except Exception as exc:
            after = await self.snapshot()
            return ActionReceipt(
                action="click", status=ActionStatus.FAILED, action_completed=False,
                effect_verified=False, before=before, after=after,
                reason=f"{type(exc).__name__}: {exc}",
            )
