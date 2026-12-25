"""Provider-neutral contracts for multi-vendor LLM calls."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Mapping, Protocol

class Capability(StrEnum):
    TEXT = "text"
    VISION = "vision"
    TOOL_CALLING = "tool_calling"
    JSON_MODE = "json_mode"

@dataclass(frozen=True, slots=True)
class ImageInput:
    data: bytes
    mime_type: str = "image/png"
    def __post_init__(self) -> None:
        if not self.data:
            raise ValueError("Image data cannot be empty.")
        if not self.mime_type.startswith("image/"):
            raise ValueError("ImageInput requires an image MIME type.")

@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    parameters: Mapping[str, Any]
    def __post_init__(self) -> None:
        if not self.name or not self.name.replace("_", "").isalnum():
            raise ValueError("Tool name must be a non-empty identifier.")

@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: Mapping[str, Any]

@dataclass(frozen=True, slots=True)
class LLMRequest:
    model: str
    messages: tuple[Mapping[str, Any], ...]
    tools: tuple[ToolDefinition, ...] = ()
    images: tuple[ImageInput, ...] = ()
    temperature: float | None = None
    max_tokens: int = 1024
    response_format: str | None = None
    def __post_init__(self) -> None:
        if not self.model:
            raise ValueError("A model name is required.")
        if not self.messages:
            raise ValueError("At least one message is required.")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be positive.")

@dataclass(frozen=True, slots=True)
class LLMResponse:
    provider: str
    model: str
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)

@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    features: frozenset[Capability] = frozenset({Capability.TEXT})
    def supports(self, required: frozenset[Capability]) -> bool:
        return required.issubset(self.features)

class ProviderError(RuntimeError):
    """Sanitized provider error; never includes request headers or API secrets."""
    def __init__(self, provider: str, message: str, *, status: int | None = None,
                 retryable: bool = False) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider, self.status, self.retryable = provider, status, retryable

class LLMProvider(Protocol):
    name: str
    capabilities: ProviderCapabilities
    def generate(self, request: LLMRequest) -> LLMResponse: ...
