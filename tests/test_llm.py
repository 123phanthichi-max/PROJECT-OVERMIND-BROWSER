from __future__ import annotations
import json
import pytest
from overmind_browser.llm import (
    Capability, LLMRequest, LLMResponse, ModelRouter, OpenAICompatibleAdapter,
    ProviderCapabilities, ProviderError, ProviderRoute, ToolDefinition, ImageInput,
    router_from_env,
)
from overmind_browser.llm.adapters import AnthropicAdapter, GeminiAdapter

class FakeProvider:
    def __init__(self, name, features, response=None, error=None):
        self.name = name
        self.capabilities = ProviderCapabilities(frozenset(features))
        self.response = response or LLMResponse(name, "test-model", content="ok")
        self.error, self.calls = error, 0
    def generate(self, request):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response

def test_router_selects_capable_provider_and_maps_model():
    text_only = FakeProvider("text", {Capability.TEXT})
    vision = FakeProvider("vision", {Capability.TEXT, Capability.VISION})
    router = ModelRouter([
        ProviderRoute(text_only, "small", 1),
        ProviderRoute(vision, "vision-model", 2,
            capabilities=ProviderCapabilities(frozenset({Capability.TEXT, Capability.VISION}))),
    ])
    request = LLMRequest("placeholder", ({"role": "user", "content": "inspect"},),
                         images=(ImageInput(b"png"),))
    assert router.generate(request).provider == "vision"
    assert text_only.calls == 0 and vision.calls == 1

def test_router_falls_back_only_on_retryable_errors_and_within_limit():
    broken = FakeProvider("broken", {Capability.TEXT},
        error=ProviderError("broken", "busy", status=429, retryable=True))
    backup = FakeProvider("backup", {Capability.TEXT})
    router = ModelRouter([ProviderRoute(broken, "a", 1), ProviderRoute(backup, "b", 2)],
                         max_fallbacks=1)
    assert router.generate(LLMRequest("x", ({"role": "user", "content": "hi"},))).provider == "backup"
    assert broken.calls == backup.calls == 1

def test_router_does_not_fallback_on_auth_errors():
    denied = FakeProvider("denied", {Capability.TEXT},
                          error=ProviderError("denied", "HTTP 401", status=401))
    backup = FakeProvider("backup", {Capability.TEXT})
    router = ModelRouter([ProviderRoute(denied, "a", 1), ProviderRoute(backup, "b", 2)])
    with pytest.raises(ProviderError):
        router.generate(LLMRequest("x", ({"role": "user", "content": "hi"},)))
    assert backup.calls == 0

def test_router_refuses_provider_without_tool_calling():
    provider = FakeProvider("plain", {Capability.TEXT})
    router = ModelRouter([ProviderRoute(provider, "x")])
    request = LLMRequest("x", ({"role": "user", "content": "click"},),
        tools=(ToolDefinition("click", "Click an element", {"type": "object"}),))
    with pytest.raises(ProviderError, match="no configured route"):
        router.generate(request)

def test_route_capabilities_default_to_text_only():
    provider = FakeProvider("vendor", {Capability.TEXT, Capability.VISION, Capability.TOOL_CALLING})
    router = ModelRouter([ProviderRoute(provider, "unspecified-model")])
    request = LLMRequest("x", ({"role": "user", "content": "inspect"},),
                         images=(ImageInput(b"png"),))
    with pytest.raises(ProviderError, match="no configured route"):
        router.generate(request)

def test_openai_compatible_adapter_normalizes_tool_calls(monkeypatch):
    from overmind_browser.llm import adapters
    def fake_post(provider, url, headers, payload, timeout):
        assert url.endswith("/chat/completions")
        assert headers["Authorization"] == "Bearer secret"
        assert payload["tools"][0]["function"]["name"] == "navigate"
        return {"model": "test", "choices": [{"finish_reason": "tool_calls",
            "message": {"content": None, "tool_calls": [{"id": "c1",
                "function": {"name": "navigate", "arguments": json.dumps({"url": "https://example.com"})}}]}}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2}}
    monkeypatch.setattr(adapters, "post_json", fake_post)
    adapter = OpenAICompatibleAdapter(name="test", api_key="secret", base_url="https://api.example/v1")
    req = LLMRequest("model", ({"role": "user", "content": "go"},),
        tools=(ToolDefinition("navigate", "Navigate", {"type": "object"}),))
    result = adapter.generate(req)
    assert result.tool_calls[0].arguments == {"url": "https://example.com"}
    assert result.input_tokens == 4

def test_native_adapters_advertise_vision_and_tool_calling():
    assert Capability.VISION in AnthropicAdapter(api_key="x").capabilities.features
    assert Capability.TOOL_CALLING in GeminiAdapter(api_key="x").capabilities.features

def test_env_loader_builds_multiple_providers_without_serializing_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_TEST_KEY", "do-not-log-this")
    monkeypatch.setenv("GEMINI_TEST_KEY", "also-secret")
    monkeypatch.setenv("OVERMIND_LLM_ROUTES", json.dumps([
        {"provider": "openai_compatible", "name": "openai", "model": "model-a",
         "api_key_env": "OPENAI_TEST_KEY", "base_url": "https://api.openai.com/v1",
         "capabilities": ["text", "tool_calling"], "priority": 1},
        {"provider": "gemini", "name": "gemini", "model": "gemini-model",
         "api_key_env": "GEMINI_TEST_KEY", "capabilities": ["text", "vision", "tool_calling"],
         "priority": 2}
    ]))
    router = router_from_env()
    assert len(router.routes) == 2
    assert router.routes[0].model == "model-a"
    assert router.routes[1].provider.name == "gemini"
    assert "do-not-log-this" not in repr(router.routes)

def test_env_loader_fails_closed_for_missing_keys_and_http_endpoints(monkeypatch):
    monkeypatch.setenv("OVERMIND_LLM_ROUTES", json.dumps([{
        "provider": "openai_compatible", "name": "x", "model": "m",
        "api_key_env": "MISSING_KEY", "base_url": "http://api.example/v1"
    }]))
    with pytest.raises(ValueError, match="Missing API key"):
        router_from_env()
    monkeypatch.setenv("MISSING_KEY", "secret")
    with pytest.raises(ValueError, match="HTTPS"):
        router_from_env()

def test_env_loader_rejects_http_for_native_provider_and_skips_disabled_routes(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_TEST_KEY", "anthropic-secret")
    monkeypatch.setenv("OVERMIND_LLM_ROUTES", json.dumps([
        {"provider": "openai_compatible", "name": "disabled", "model": "m",
         "api_key_env": "NOT_SET", "base_url": "https://api.example/v1", "enabled": False},
        {"provider": "anthropic", "name": "anthropic", "model": "m",
         "api_key_env": "ANTHROPIC_TEST_KEY", "base_url": "http://anthropic.example"}
    ]))
    with pytest.raises(ValueError, match="HTTPS"):
        router_from_env()
