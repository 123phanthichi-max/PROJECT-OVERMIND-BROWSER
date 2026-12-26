from __future__ import annotations

import json

import pytest

from overmind_browser.llm import (
    Capability,
    LLMRequest,
    ModelRouter,
    OpenAICompatibleAdapter,
    ProviderCapabilities,
    ProviderError,
    ProviderRoute,
    ToolCall,
    ToolDefinition,
    adapters,
)


def event(delta=None, finish=None, usage=None):
    payload = {"choices": [{"index": 0, "delta": delta or {}, "finish_reason": finish}]}
    if usage is not None:
        payload["usage"] = usage
    return json.dumps(payload)


def request():
    return LLMRequest(
        model="test-model", messages=({"role": "user", "content": "move"},),
        tools=(ToolDefinition("key_down", "hold", {
            "type": "object", "properties": {"key": {"type": "string"},
            "hold_ms": {"type": "integer"}}, "required": ["key", "hold_ms"],
        }),),
    )


def adapter():
    return OpenAICompatibleAdapter(name="test", api_key="dummy",
        base_url="https://provider.invalid",
        capabilities=ProviderCapabilities(frozenset({
            Capability.TEXT, Capability.TOOL_CALLING, Capability.VISION,
        })))


def test_sse_stream_accumulates_fragmented_arguments_and_dispatches_when_complete(monkeypatch):
    chunks = [
        event({"tool_calls": [{"index": 0, "id": "call_", "function": {
            "name": "key_", "arguments": '{"key":'
        }}]}),
        event({"tool_calls": [{"index": 0, "id": "1", "function": {
            "name": "down", "arguments": '"ArrowUp",'
        }}]}),
        event({"tool_calls": [{"index": 0, "function": {
            "arguments": '"hold_ms":250}'
        }}]}),
        event({}, finish="tool_calls", usage={"prompt_tokens": 10, "completion_tokens": 4}),
    ]
    monkeypatch.setattr(adapters, "stream_json_lines", lambda *a, **k: iter(chunks))
    seen = []
    result = adapter().stream_generate(request(), seen.append)
    assert seen == [ToolCall("call_1", "key_down", {"key": "ArrowUp", "hold_ms": 250})]
    assert result.tool_calls == tuple(seen)
    assert result.input_tokens == 10 and result.output_tokens == 4


def test_sse_stream_handles_interleaved_parallel_tool_calls(monkeypatch):
    chunks = [event({"tool_calls": [
        {"index": 0, "id": "a", "function": {"name": "key_down",
            "arguments": json.dumps({"key": "ArrowUp"})}},
        {"index": 1, "id": "b", "function": {"name": "key_down",
            "arguments": json.dumps({"key": "ArrowLeft"})}},
    ]}), event({}, finish="tool_calls")]
    monkeypatch.setattr(adapters, "stream_json_lines", lambda *a, **k: iter(chunks))
    seen = []
    result = adapter().stream_generate(request(), seen.append)
    assert [c.id for c in seen] == ["a", "b"]
    assert [c.arguments["key"] for c in result.tool_calls] == ["ArrowUp", "ArrowLeft"]


def test_sse_stream_rejects_incomplete_arguments_without_dispatch(monkeypatch):
    chunks = [event({"tool_calls": [{"index": 0, "id": "a", "function": {
        "name": "key_down", "arguments": '{"key":'
    }}]}), event({}, finish="tool_calls")]
    monkeypatch.setattr(adapters, "stream_json_lines", lambda *a, **k: iter(chunks))
    seen = []
    with pytest.raises(ProviderError, match="incomplete"):
        adapter().stream_generate(request(), seen.append)
    assert seen == []


def test_router_falls_back_to_generate_for_non_streaming_provider():
    class PlainProvider:
        name = "plain"
        capabilities = ProviderCapabilities(frozenset({Capability.TEXT, Capability.TOOL_CALLING}))
        def generate(self, req):
            from overmind_browser.llm import LLMResponse
            return LLMResponse("plain", req.model, tool_calls=(
                ToolCall("one", "key_down", {"key": "ArrowUp", "hold_ms": 100}),))
    router = ModelRouter([ProviderRoute(PlainProvider(), "plain", capabilities=PlainProvider.capabilities)])
    seen = []
    result = router.generate_streaming(request(), on_tool_call=seen.append,
        required=frozenset({Capability.TEXT, Capability.TOOL_CALLING}))
    assert result.tool_calls == tuple(seen)
    assert seen[0].id == "one"


def test_router_does_not_retry_provider_after_any_tool_was_dispatched():
    class BrokenStreamingProvider:
        name = "broken"
        capabilities = ProviderCapabilities(frozenset({Capability.TEXT, Capability.TOOL_CALLING}))
        def stream_generate(self, req, callback):
            callback(ToolCall("one", "key_down", {"key": "ArrowUp", "hold_ms": 100}))
            raise ProviderError("broken", "connection dropped", retryable=True)
    class BackupProvider:
        name = "backup"
        capabilities = BrokenStreamingProvider.capabilities
        def generate(self, req):
            raise AssertionError("must not replay after dispatched action")
    router = ModelRouter([
        ProviderRoute(BrokenStreamingProvider(), "broken", priority=1, capabilities=BrokenStreamingProvider.capabilities),
        ProviderRoute(BackupProvider(), "backup", priority=2, capabilities=BackupProvider.capabilities),
    ], max_fallbacks=1)
    seen = []
    with pytest.raises(ProviderError):
        router.generate_streaming(request(), on_tool_call=seen.append,
            required=frozenset({Capability.TEXT, Capability.TOOL_CALLING}))
    assert [c.id for c in seen] == ["one"]


def test_openai_adapter_falls_back_when_gateway_rejects_streaming(monkeypatch):
    from overmind_browser.llm import LLMResponse
    def unsupported(*args, **kwargs):
        raise ProviderError("test", "HTTP 405", status=405)
    monkeypatch.setattr(adapters, "stream_json_lines", unsupported)
    monkeypatch.setattr(OpenAICompatibleAdapter, "generate", lambda self, req:
        LLMResponse("test", req.model, tool_calls=(
            ToolCall("fallback-1", "key_down", {"key": "ArrowUp", "hold_ms": 100}),)))
    seen = []
    result = adapter().stream_generate(request(), seen.append)
    assert result.raw["stream_fallback"] is True
    assert result.tool_calls == tuple(seen)
