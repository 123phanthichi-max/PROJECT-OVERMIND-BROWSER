"""Capability-aware model routing with explicit, bounded fallback."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from .types import (
    Capability,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderCapabilities,
    ProviderError,
)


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

    def generate_streaming(self, request: LLMRequest, *,
                           on_tool_call, required: frozenset[Capability] | None = None) -> LLMResponse:
        """Use provider streaming when available; otherwise preserve the normal response path."""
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
            dispatched = False
            def dispatch(call):
                nonlocal dispatched
                dispatched = True
                on_tool_call(call)
            try:
                routed = LLMRequest(model=route.model, messages=request.messages,
                    tools=request.tools, images=request.images, temperature=request.temperature,
                    max_tokens=request.max_tokens, response_format=request.response_format)
                streamer = getattr(route.provider, "stream_generate", None)
                if callable(streamer):
                    return streamer(routed, dispatch)
                response = route.provider.generate(routed)
                for call in response.tool_calls:
                    dispatch(call)
                return replace(response, raw={**response.raw, "stream_fallback": True})
            except ProviderError as exc:
                failures.append(f"{route.provider.name}: {exc}")
                # Never replay a task on a fallback provider after an action was dispatched.
                if dispatched or not exc.retryable:
                    break
        raise ProviderError("router", "eligible streaming routes failed (" + "; ".join(failures) + ")")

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
