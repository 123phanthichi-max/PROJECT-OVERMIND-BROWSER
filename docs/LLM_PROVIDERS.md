# Multi-provider LLM integration

OVERMIND-BROWSER uses provider adapters and a capability-aware router. The browser agent can
switch vendors without changing its orchestration contract.

## Supported adapter families

- OpenAI Chat Completions-compatible endpoints: OpenAI, DeepSeek, Groq, Mistral, Together AI,
  OpenRouter and compatible gateways. Supply the provider's documented base URL and model ID.
- Local OpenAI-compatible runtimes such as Ollama: use `local_openai_compatible`; keyless mode
  is restricted to `localhost`, `127.0.0.1`, or `::1` loopback endpoints.
- Anthropic Messages API.
- Google Gemini generateContent API.

Individual models differ in tool calling, vision, JSON output, context size, rate limits and
regional availability. Declare capabilities for each configured model; do not assume every
model from a vendor supports every feature.

## Server-side configuration

The server reads secrets from environment variables or a secret manager. Never put provider keys
in Android preferences, browser JavaScript, source files, Git commits, task prompts or logs.
The `local_openai_compatible` route is the only keyless mode and rejects non-loopback URLs. Declare only capabilities that your exact local model actually supports; add `vision` and `tool_calling` only after verifying them.
Do not expose an unauthenticated local inference port to the public internet.
Never expose raw provider exceptions or request headers to the dashboard.

Set `OVERMIND_LLM_ROUTES` to a JSON array. The config stores environment-variable names, not
secret values:

```json
[
  {
    "provider": "openai_compatible",
    "name": "openai",
    "model": "gpt-4.1-mini",
    "api_key_env": "OPENAI_API_KEY",
    "base_url": "https://api.openai.com/v1",
    "capabilities": ["text", "vision", "tool_calling", "json_mode"],
    "priority": 10
  },
  {
    "provider": "local_openai_compatible",
    "name": "ollama-local",
    "model": "your-local-model",
    "base_url": "http://127.0.0.1:11434/v1",
    "capabilities": ["text"],
    "priority": 5
  },
  {
    "provider": "anthropic",
    "name": "anthropic",
    "model": "claude-sonnet-4-20250514",
    "api_key_env": "ANTHROPIC_API_KEY",
    "capabilities": ["text", "vision", "tool_calling"],
    "priority": 20
  },
  {
    "provider": "gemini",
    "name": "gemini",
    "model": "gemini-2.5-flash",
    "api_key_env": "GEMINI_API_KEY",
    "capabilities": ["text", "vision", "tool_calling", "json_mode"],
    "priority": 30
  }
]
```

Then build the router in the server process:

```python
from overmind_browser.llm import router_from_env
router = router_from_env(max_fallbacks=1)
```

For DeepSeek, Groq, Mistral, Together or OpenRouter, use provider `openai_compatible` with
that vendor's documented HTTPS base URL and model identifier. Do not assume OpenAI's URL works
for another vendor. The route's capability list is model-specific and deliberately defaults to
text only if omitted.

## Routing and fallback

- Routes are ordered by ascending priority.
- The router filters providers by declared model capabilities before sending a request.
- Screenshots require `vision`; tool definitions require `tool_calling`; JSON mode requires
  `json_mode`.
- Fallback is bounded by `max_fallbacks` and occurs only for network/timeout, rate-limit,
  conflict, or server errors. Authentication and invalid-request errors do not silently switch.
- The caller controls max_tokens, temperature and JSON response mode.
- Returned tool calls are data, not permission to act. The Agent Orchestrator must validate tool
  names and arguments, enforce policy and approval gates, execute the action, then send the
  observed result in a subsequent model turn.

## Current boundary

This implementation adds provider-neutral contracts, three native adapter families,
OpenAI-compatible transport, image payload normalization, environment configuration and bounded
model routing. It does not yet wire an LLM into the HTTP dashboard or run an autonomous browser
task loop. That is the next Agent Orchestrator stage.
