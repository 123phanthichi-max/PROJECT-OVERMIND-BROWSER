"""Environment-driven provider configuration. Secret values are read, never serialized."""
from __future__ import annotations
import json
import os
from .adapters import AnthropicAdapter, GeminiAdapter, OpenAICompatibleAdapter
from .router import ModelRouter, ProviderRoute
from .types import Capability, ProviderCapabilities

def router_from_env(*, variable: str = "OVERMIND_LLM_ROUTES",
                    max_fallbacks: int = 1) -> ModelRouter:
    """Build routes from JSON config; API keys are referenced by env-var name only.

    Remote routes require api_key_env. local_openai_compatible permits no key only for localhost or a literal loopback IP.
    """
    raw = os.environ.get(variable, "")
    if not raw:
        raise ValueError(f"{variable} is not configured.")
    try:
        specs = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError(f"{variable} must contain valid JSON.") from None
    if not isinstance(specs, list) or not specs:
        raise ValueError(f"{variable} must be a non-empty JSON array.")
    routes = []
    allowed = {"provider", "name", "model", "api_key_env", "capabilities",
               "priority", "base_url", "timeout", "enabled"}
    for index, spec in enumerate(specs):
        if not isinstance(spec, dict) or set(spec) - allowed:
            raise ValueError(f"Invalid provider route at index {index}.")
        if spec.get("enabled", True) is False:
            continue
        try:
            kind, name = spec["provider"], spec["name"]
            model = spec["model"]
            if not all(isinstance(v, str) and v.strip() for v in (kind, name, model)):
                raise ValueError("provider, name and model must be non-empty strings")
            key_env = spec.get("api_key_env")
            if key_env is not None and (not isinstance(key_env, str) or not key_env.strip()):
                raise ValueError("api_key_env must be a non-empty string when provided")
            key = os.environ.get(key_env) if key_env else None
            if kind != "local_openai_compatible" and not key:
                raise ValueError(f"Missing API key environment variable: {key_env or 'api_key_env'}")
            if kind == "local_openai_compatible" and key:
                raise ValueError("local_openai_compatible must not be configured with an API key")
            features = frozenset(Capability(value) for value in spec.get("capabilities", ["text"]))
            caps = ProviderCapabilities(features)
            timeout = float(spec.get("timeout", 60))
            if timeout <= 0:
                raise ValueError("timeout must be positive")
            base_url = spec.get("base_url")
            if kind in {"openai_compatible", "local_openai_compatible"}:
                if not isinstance(base_url, str) or not base_url:
                    raise ValueError("OpenAI-compatible routes require base_url")
                if kind == "openai_compatible" and not base_url.startswith("https://"):
                    raise ValueError("Remote provider base_url must use HTTPS")
                adapter = OpenAICompatibleAdapter(name=name, api_key=key, base_url=base_url,
                    capabilities=ProviderCapabilities(frozenset({
                        Capability.TEXT, Capability.VISION, Capability.TOOL_CALLING,
                        Capability.JSON_MODE})), timeout=timeout)
            elif base_url is not None and (
                not isinstance(base_url, str) or not base_url.startswith("https://")
            ):
                raise ValueError("Provider base_url must use HTTPS")
            elif kind == "anthropic":
                adapter = AnthropicAdapter(api_key=key, base_url=base_url or
                    "https://api.anthropic.com", timeout=timeout)
            elif kind == "gemini":
                adapter = GeminiAdapter(api_key=key, base_url=base_url or
                    "https://generativelanguage.googleapis.com", timeout=timeout)
            else:
                raise ValueError(f"Unsupported provider type: {kind}")
            routes.append(ProviderRoute(adapter, model, int(spec.get("priority", 100)),
                                        True, caps))
        except (KeyError, TypeError, ValueError) as exc:
            # Error text contains config metadata only, never secret values.
            raise ValueError(f"Invalid provider route at index {index}: {exc}") from None
    if not routes:
        raise ValueError("No enabled provider routes are configured.")
    return ModelRouter(routes, max_fallbacks=max_fallbacks)
