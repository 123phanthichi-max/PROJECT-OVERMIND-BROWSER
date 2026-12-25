"""Capability-aware model routing with explicit, bounded fallback."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Iterable
from .types import (Capability, LLMProvider, LLMRequest, LLMResponse,
                    ProviderCapabilities, ProviderError)

@dataclass(frozen=True, slots=True)
class ProviderRoute:
    provider: LLMProvider
    model: str
    priority: int = 100
    enabled: bool = True
    capabilities: ProviderCapabilities = field(default_factory=lambda:
        ProviderCapabilities(frozenset({Capability.TEXT})))

    def supports(self, required: frozenset[Capability]) -> bool:
        return self.capabilities.supports(required)

class ModelRouter:
    def __init__(self, routes: Iterable[ProviderRoute], *, max_fallbacks: int = 1) -> None:
        self.routes = tuple(sorted((r for r in routes if r.enabled), key=lambda r: r.priority))
        self.max_fallbacks = max(0, max_fallbacks)
        if not self.routes:
            raise ValueError("At least one enabled provider route is required.")

    def generate(self, request: LLMRequest, *,
                 required: frozenset[Capability] | None = None) -> LLMResponse:
        needed = required or frozenset({Capability.TEXT})
        if request.images:
            needed = needed | frozenset({Capability.VISION})
        if request.tools:
            needed = needed | frozenset({Capability.TOOL_CALLING})
        if request.response_format == "json":
            needed = needed | frozenset({Capability.JSON_MODE})
        candidates = [r for r in self.routes if r.supports(needed)]
        if not candidates:
            raise ProviderError("router", "no configured route supports required capabilities")
        failures: list[str] = []
        for attempt, route in enumerate(candidates):
            if attempt > self.max_fallbacks:
                break
            try:
                routed = LLMRequest(model=route.model, messages=request.messages,
                    tools=request.tools, images=request.images, temperature=request.temperature,
                    max_tokens=request.max_tokens, response_format=request.response_format)
                return route.provider.generate(routed)
            except ProviderError as exc:
                failures.append(f"{route.provider.name}: {exc}")
                if not exc.retryable:
                    break
        raise ProviderError("router", "eligible routes failed (" + "; ".join(failures) + ")")
