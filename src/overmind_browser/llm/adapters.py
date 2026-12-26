"""Native and OpenAI-compatible provider adapters."""
from __future__ import annotations

import base64
import json
import ipaddress
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlsplit

from .http import post_json, stream_json_lines
from .types import (
    Capability,
    LLMRequest,
    LLMResponse,
    ProviderCapabilities,
    ProviderError,
    ToolCall,
    ToolDefinition,
)


def _is_loopback_endpoint(base_url: str) -> bool:
    """Allow unauthenticated inference only on loopback interfaces."""
    try:
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        host = parsed.hostname.rstrip(".").lower()
        if host == "localhost":
            return True
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _openai_tools(tools: tuple[ToolDefinition, ...]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
             "parameters": dict(t.parameters)}} for t in tools]

def _tool_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value or "{}")
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return dict(value) if isinstance(value, dict) else {}


def _anthropic_messages(request: LLMRequest) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    for message in request.messages:
        role = message.get("role")
        if role == "system":
            continue
        if role == "tool":
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": str(message.get("tool_call_id", "")),
                "content": str(message.get("content", "")),
            })
            continue
        if tool_results:
            messages.append({"role": "user", "content": tool_results})
            tool_results = []
        if role == "assistant" and message.get("tool_calls"):
            blocks: list[dict[str, Any]] = []
            if message.get("content"):
                blocks.append({"type": "text", "text": str(message["content"])})
            for call in message["tool_calls"]:
                function = call.get("function", {})
                blocks.append({
                    "type": "tool_use", "id": str(call.get("id", "")),
                    "name": str(function.get("name", "")),
                    "input": _tool_arguments(function.get("arguments", {})),
                })
            messages.append({"role": "assistant", "content": blocks})
        else:
            messages.append({"role": "assistant" if role == "assistant" else "user",
                             "content": message.get("content", "")})
    if tool_results:
        messages.append({"role": "user", "content": tool_results})
    return messages


def _gemini_contents(request: LLMRequest) -> list[dict[str, Any]]:
    call_names: dict[str, str] = {}
    for message in request.messages:
        for call in message.get("tool_calls", []):
            function = call.get("function", {})
            call_names[str(call.get("id", ""))] = str(function.get("name", ""))
    contents: list[dict[str, Any]] = []
    last_user = next((i for i in range(len(request.messages) - 1, -1, -1)
                      if request.messages[i].get("role") == "user"), None)
    for index, message in enumerate(request.messages):
        role = message.get("role")
        if role == "system":
            continue
        if role == "tool":
            tool_id = str(message.get("tool_call_id", ""))
            raw = message.get("content", "")
            try:
                response = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                response = {"result": str(raw)}
            if not isinstance(response, dict):
                response = {"result": response}
            contents.append({"role": "user", "parts": [{
                "functionResponse": {
                    "name": call_names.get(tool_id, "unknown_tool"),
                    "response": response,
                }
            }]})
            continue
        parts: list[dict[str, Any]] = []
        if message.get("content"):
            parts.append({"text": str(message["content"])})
        if role == "assistant":
            for call in message.get("tool_calls", []):
                function = call.get("function", {})
                parts.append({"functionCall": {
                    "name": str(function.get("name", "")),
                    "args": _tool_arguments(function.get("arguments", {})),
                }})
        if index == last_user:
            for image in request.images:
                parts.append({"inline_data": {
                    "mime_type": image.mime_type,
                    "data": base64.b64encode(image.data).decode("ascii"),
                }})
        if parts:
            contents.append({"role": "model" if role == "assistant" else "user",
                             "parts": parts})
    return contents


def _openai_messages(request: LLMRequest) -> list[dict[str, Any]]:
    messages = [dict(m) for m in request.messages]
    if request.images:
        index = next((i for i in range(len(messages)-1, -1, -1)
                      if messages[i].get("role") == "user"), None)
        if index is None:
            raise ValueError("Images require a user message.")
        current = messages[index].get("content", "")
        parts = [{"type": "text", "text": current}] if isinstance(current, str) else list(current)
        for image in request.images:
            encoded = base64.b64encode(image.data).decode("ascii")
            parts.append({"type": "image_url", "image_url": {
                "url": f"data:{image.mime_type};base64,{encoded}"}})
        messages[index]["content"] = parts
    return messages

class OpenAICompatibleAdapter:
    """OpenAI Chat Completions-compatible API: OpenAI, DeepSeek, Groq, Mistral, etc."""
    def __init__(self, *, name: str, api_key: str | None, base_url: str,
                 capabilities: ProviderCapabilities | None = None,
                 timeout: float = 60.0) -> None:
        if not api_key and not _is_loopback_endpoint(base_url):
            raise ValueError(f"{name} without an API key must use a loopback URL.")
        self.name, self.api_key = name, api_key
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.capabilities = capabilities or ProviderCapabilities(frozenset({
            Capability.TEXT, Capability.TOOL_CALLING, Capability.VISION, Capability.JSON_MODE
        }))

    def stream_generate(self, request: LLMRequest,
                        on_tool_call: Callable[[ToolCall], None]) -> LLMResponse:
        """Stream OpenAI-compatible deltas and dispatch each complete tool JSON object."""
        if request.images and not self.capabilities.supports(frozenset({Capability.VISION})):
            raise ProviderError(self.name, "vision is not supported by this configured route")
        if request.tools and not self.capabilities.supports(frozenset({Capability.TOOL_CALLING})):
            raise ProviderError(self.name, "tool calling is not supported")
        payload: dict[str, Any] = {"model": request.model, "messages": _openai_messages(request),
                                   "max_tokens": request.max_tokens, "stream": True}
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.tools:
            payload.update(tools=_openai_tools(request.tools), tool_choice="auto")
        if request.response_format == "json":
            if not self.capabilities.supports(frozenset({Capability.JSON_MODE})):
                raise ProviderError(self.name, "JSON mode is not supported")
            payload["response_format"] = {"type": "json_object"}

        content_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        emitted: set[int] = set()
        finish_reason = None
        saw_done = False
        usage: dict[str, Any] = {}
        try:
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            stream_events = stream_json_lines(self.name, self.base_url + "/chat/completions",
                headers, payload, self.timeout)
            for data_line in stream_events:
                if data_line == "[DONE]":
                    saw_done = True
                    break
                try:
                    event = json.loads(data_line)
                except json.JSONDecodeError:
                    raise ProviderError(self.name, "invalid JSON event in SSE stream") from None
                if not isinstance(event, dict):
                    continue
                usage = event.get("usage") or usage
                choices = event.get("choices") or []
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str):
                    content_parts.append(content)
                for part in delta.get("tool_calls") or []:
                    index = part.get("index")
                    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < 64:
                        raise ProviderError(self.name, "invalid tool-call index in stream")
                    state = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                    function = part.get("function") or {}
                    new_arguments = function.get("arguments")
                    if index in emitted and isinstance(new_arguments, str) and new_arguments.strip():
                        raise ProviderError(self.name, "tool arguments changed after completion")
                    if part.get("id"):
                        state["id"] += str(part["id"])
                    if function.get("name"):
                        state["name"] += str(function["name"])
                    if index not in emitted and isinstance(new_arguments, str):
                        state["arguments"] += new_arguments
                    if index not in emitted and state["id"] and state["name"] and state["arguments"]:
                        try:
                            parsed = json.loads(state["arguments"])
                        except json.JSONDecodeError:
                            parsed = None
                        if isinstance(parsed, dict):
                            call = ToolCall(state["id"], state["name"], parsed)
                            on_tool_call(call)
                            emitted.add(index)
                if choice.get("finish_reason") is not None:
                    finish_reason = choice.get("finish_reason")

        except ProviderError as exc:
            # Some OpenAI-compatible gateways reject stream=true or return JSON instead of SSE.
            # Fall back to the same provider's ordinary endpoint only before any action dispatch.
            unsupported = exc.status in {400, 404, 405, 415} or "did not return an SSE stream" in str(exc)
            if not unsupported:
                raise
            return self._generate_then_dispatch(request, on_tool_call)

        if not saw_done and finish_reason is None:
            raise ProviderError(self.name, "SSE stream ended before a completion marker", retryable=True)
        if len(emitted) != len(calls):
            raise ProviderError(self.name, "stream ended with incomplete tool-call arguments")
        ordered = tuple(ToolCall(calls[i]["id"], calls[i]["name"],
                                 json.loads(calls[i]["arguments"]))
                        for i in sorted(calls))
        return LLMResponse(self.name, request.model, content="".join(content_parts),
            tool_calls=ordered, finish_reason=finish_reason,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            raw={"streamed": True})

    def _generate_then_dispatch(self, request: LLMRequest,
                                on_tool_call: Callable[[ToolCall], None]) -> LLMResponse:
        response = self.generate(request)
        for call in response.tool_calls:
            on_tool_call(call)
        from dataclasses import replace
        return replace(response, raw={**response.raw, "stream_fallback": True})

    def generate(self, request: LLMRequest) -> LLMResponse:
        if request.images and not self.capabilities.supports(frozenset({Capability.VISION})):
            raise ProviderError(self.name, "vision is not supported by this configured route")
        if request.tools and not self.capabilities.supports(frozenset({Capability.TOOL_CALLING})):
            raise ProviderError(self.name, "tool calling is not supported")
        payload: dict[str, Any] = {"model": request.model, "messages": _openai_messages(request),
                                   "max_tokens": request.max_tokens}
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.tools:
            payload.update(tools=_openai_tools(request.tools), tool_choice="auto")
        if request.response_format == "json":
            if not self.capabilities.supports(frozenset({Capability.JSON_MODE})):
                raise ProviderError(self.name, "JSON mode is not supported")
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = post_json(self.name, self.base_url + "/chat/completions",
                         headers, payload, self.timeout)
        try:
            choice, message = data["choices"][0], data["choices"][0]["message"]
            calls = []
            for call in message.get("tool_calls", []):
                fn = call["function"]
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("Tool arguments must be an object.")
                calls.append(ToolCall(str(call.get("id", "")), str(fn["name"]), args))
            usage = data.get("usage") or {}
            return LLMResponse(self.name, str(data.get("model", request.model)),
                content=message.get("content") or "", tool_calls=tuple(calls),
                finish_reason=choice.get("finish_reason"),
                input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                raw=data)
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(self.name, "unexpected Chat Completions response") from None

class AnthropicAdapter:
    def __init__(self, *, api_key: str, base_url: str = "https://api.anthropic.com",
                 timeout: float = 60.0) -> None:
        if not api_key:
            raise ValueError("Anthropic API key is required.")
        self.name, self.api_key = "anthropic", api_key
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.capabilities = ProviderCapabilities(frozenset({
            Capability.TEXT, Capability.VISION, Capability.TOOL_CALLING
        }))

    def generate(self, request: LLMRequest) -> LLMResponse:
        if request.response_format == "json":
            raise ProviderError(self.name, "JSON mode is not supported by this adapter")
        messages = _anthropic_messages(request)
        system = next((str(m.get("content", "")) for m in request.messages
                       if m.get("role") == "system"), None)
        if request.images:
            index = next((i for i in range(len(messages)-1, -1, -1)
                          if messages[i].get("role") == "user"), None)
            if index is None:
                raise ValueError("Images require a user message.")
            current = messages[index].get("content", "")
            parts = [{"type": "text", "text": current}] if isinstance(current, str) else list(current)
            for image in request.images:
                parts.append({"type": "image", "source": {"type": "base64",
                    "media_type": image.mime_type,
                    "data": base64.b64encode(image.data).decode("ascii")}})
            messages[index]["content"] = parts
        payload: dict[str, Any] = {"model": request.model, "messages": messages,
                                   "max_tokens": request.max_tokens}
        if system:
            payload["system"] = system
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.tools:
            payload["tools"] = [{"name": t.name, "description": t.description,
                                 "input_schema": dict(t.parameters)} for t in request.tools]
        data = post_json(self.name, self.base_url + "/v1/messages",
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, payload, self.timeout)
        try:
            text_parts, calls = [], []
            for block in data["content"]:
                if block.get("type") == "text":
                    text_parts.append(block.get("text", ""))
                elif block.get("type") == "tool_use":
                    calls.append(ToolCall(str(block.get("id", "")), str(block["name"]),
                                          block.get("input") or {}))
            usage = data.get("usage") or {}
            return LLMResponse(self.name, str(data.get("model", request.model)),
                content="".join(text_parts), tool_calls=tuple(calls),
                finish_reason=data.get("stop_reason"), input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"), raw=data)
        except (KeyError, TypeError):
            raise ProviderError(self.name, "unexpected Messages API response") from None

class GeminiAdapter:
    def __init__(self, *, api_key: str, base_url: str = "https://generativelanguage.googleapis.com",
                 timeout: float = 60.0) -> None:
        if not api_key:
            raise ValueError("Gemini API key is required.")
        self.name, self.api_key = "gemini", api_key
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.capabilities = ProviderCapabilities(frozenset({
            Capability.TEXT, Capability.VISION, Capability.TOOL_CALLING, Capability.JSON_MODE
        }))

    def generate(self, request: LLMRequest) -> LLMResponse:
        system = next((str(m.get("content", "")) for m in request.messages
                       if m.get("role") == "system"), None)
        last_user = next((i for i in range(len(request.messages)-1, -1, -1)
                          if request.messages[i].get("role") == "user"), None)
        if request.images and last_user is None:
            raise ValueError("Images require a user message.")
        contents = _gemini_contents(request)
        generation: dict[str, Any] = {"maxOutputTokens": request.max_tokens}
        if request.temperature is not None:
            generation["temperature"] = request.temperature
        if request.response_format == "json":
            generation["responseMimeType"] = "application/json"
        payload: dict[str, Any] = {"contents": contents, "generationConfig": generation}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if request.tools:
            payload["tools"] = [{"function_declarations": [{
                "name": t.name, "description": t.description, "parameters": dict(t.parameters)
            } for t in request.tools]}]
        url = f"{self.base_url}/v1beta/models/{quote(request.model, safe='')}:generateContent"
        data = post_json(self.name, url, {"x-goog-api-key": self.api_key},
                         payload, self.timeout)
        try:
            candidate = data["candidates"][0]
            text_parts, calls = [], []
            for part_index, part in enumerate(candidate["content"]["parts"]):
                if "text" in part:
                    text_parts.append(part["text"])
                elif "functionCall" in part:
                    call = part["functionCall"]
                    calls.append(ToolCall(str(call.get("id") or f"gemini-{part_index}"), call["name"],
                                          call.get("args") or {}))
            usage = data.get("usageMetadata") or {}
            return LLMResponse(self.name, request.model, content="".join(text_parts),
                tool_calls=tuple(calls), finish_reason=candidate.get("finishReason"),
                input_tokens=usage.get("promptTokenCount"),
                output_tokens=usage.get("candidatesTokenCount"), raw=data)
        except (KeyError, IndexError, TypeError):
            raise ProviderError(self.name, "unexpected Gemini response") from None
