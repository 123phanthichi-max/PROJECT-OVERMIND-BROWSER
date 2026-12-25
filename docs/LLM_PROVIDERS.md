# Multi-provider LLM integration

OVERMIND-BROWSER uses provider adapters and a capability-aware router. The browser agent can
switch vendors without changing its orchestration contract.

## Supported adapter families

- OpenAI Chat Completions-compatible endpoints: OpenAI, DeepSeek, Groq, Mistral, Together AI,
  OpenRouter and compatible gateways. Supply the provider's documented base URL and model ID.
- Anthropic Messages API.
- Google Gemini generateContent API.

Individual models differ in tool calling, vision, JSON output, context size, rate limits and
regional availability. Capability declarations must match the selected model, not just the vendor.

## Server-side setup

Construct adapters in the server process using environment variables or a secret manager. Never
put provider keys in Android preferences, browser JavaScript, source files, Git commits, task
prompts or logs. Never expose raw provider exceptions or request headers to the dashboard.

Example (server-side Python):

```python
import os
from overmind_browser.llm import (
    AnthropicAdapter, GeminiAdapter, ModelRouter, OpenAICompatibleAdapter, ProviderRoute,
)

router = ModelRouter([
    ProviderRoute(OpenAICompatibleAdapter(
        name="openai", api_key=os.environ["OPENAI_API_KEY"],
        base_url="https://api.openai.com/v1"), "gpt-4.1-mini", priority=10),
    ProviderRoute(AnthropicAdapter(api_key=os.environ["ANTHROPIC_API_KEY"]),
                  "claude-sonnet-4-20250514", priority=20),
    ProviderRoute(GeminiAdapter(api_key=os.environ["GEMINI_API_KEY"]),
                  "gemini-2.5-flash", priority=30),
])
```

For DeepSeek, Groq, Mistral, Together or OpenRouter, use OpenAICompatibleAdapter with that
vendor's documented base URL and model identifier. Do not assume the OpenAI base URL works
for another vendor.

## Routing and fallback

- Routes are ordered by ascending priority.
- The router filters providers by required capabilities before sending a request.
- Screenshots require vision; tool definitions require tool_calling; JSON mode requires json_mode.
- Fallback is bounded by max_fallbacks and occurs only for network/timeout, rate-limit, conflict,
  or server errors. Authentication and invalid-request errors do not silently switch providers.
- The caller controls max_tokens, temperature and JSON response mode.
- Returned tool calls are data, not permission to act. The Agent Orchestrator must validate tool
  names and arguments, enforce policy and approval gates, execute the action, then send the
  observed result in a subsequent model turn.

## Current boundary

This implementation adds provider-neutral contracts, three native adapter families,
OpenAI-compatible transport, image payload normalization and bounded model routing. It does
not yet wire an LLM into the HTTP dashboard or run an autonomous browser task loop. That is the
next Agent Orchestrator stage.
