# InstaBox quick connection

This is the lowest-friction prototype path. It needs no InstaBox account API key or Machine ID in the Android app.

## 1. Start the endpoint

From the repository root in the machine terminal, run one command:

```sh
bash scripts/start_instabox.sh
```

The script creates a small virtual environment, installs the project and Playwright, downloads Chromium on first start, then starts the service in the background and prints the pairing code. The log is saved in `.overmind/server.log`. Enter the code only in your OVERMIND app.

## 2. Configure one or more model providers

The agent requires at least one API route with tool-calling capability. Set the provider keys as environment variables in the InstaBox machine terminal. Keys are never entered into the Android app or saved in the repository.

Example for OpenAI-compatible endpoints (you can add DeepSeek, Groq, Mistral, Together AI or OpenRouter by changing the HTTPS base URL and model name):

```sh
export OPENAI_API_KEY="your-key"
export DEEPSEEK_API_KEY="your-key"
export OVERMIND_LLM_ROUTES='[
  {"provider":"openai_compatible","name":"openai","model":"YOUR_TOOL_CAPABLE_MODEL","api_key_env":"OPENAI_API_KEY","base_url":"https://api.openai.com/v1","capabilities":["text","tool_calling"],"priority":10},
  {"provider":"openai_compatible","name":"deepseek","model":"YOUR_TOOL_CAPABLE_MODEL","api_key_env":"DEEPSEEK_API_KEY","base_url":"https://api.deepseek.com/v1","capabilities":["text","tool_calling"],"priority":20}
]'
```

Native `anthropic` and `gemini` provider routes are also supported. Add each as another JSON object with `provider`, `name`, `model`, `api_key_env`, and `capabilities`. Use `["text","tool_calling"]` for the browser agent. Fallback is bounded and only occurs for retryable provider failures. If no route is configured, browser controls still work but AI tasks are unavailable.

## 3. Publish the port privately

Open the machine's Ports panel in the InstaBox dashboard and publish TCP port `8765` as a **private HTTPS port**. This dashboard flow is easiest because it avoids needing a separate CLI login. If using the CLI instead, the documented shape is:

```sh
instabox port publish <machine> 8765 --private
```

The InstaBox dashboard's Ports/Publish control is also suitable if it offers the private option. Use the private URL/token flow. Do not publish an unauthenticated browser-control API publicly.

## 4. Pair Android

Paste the private HTTPS URL into the server field and the pairing code printed by the server into the pairing-code field. The app sends the code to `/pair` in an HTTPS POST body (not the URL); the server exchanges it for an HttpOnly session cookie and redirects to the dashboard.

## Security and limitations

- The pairing code is generated at process start and is not an InstaBox account API key.
- The app accepts remote HTTPS only.
- The private port token and pairing code grant access; never commit or publicly share them.
- The pairing code is single-use. Restarting the server generates a new code and invalidates previous session cookies.
- The authenticated dashboard can navigate to public HTTP(S) websites and request a screenshot. Local/private IP destinations are blocked by a DNS/IP guard; network-level egress filtering is still recommended because application checks are not a perfect SSRF boundary.
- The authenticated dashboard exposes CSS-selector click through the browser worker. The receipt means the click command executed, not that the page-level goal succeeded.
- The session cookie is always marked `Secure`; the Android app must connect through the private HTTPS URL, not plain HTTP.

## Endpoints

- `GET /health`: health probe.
- `POST /pair` (`application/x-www-form-urlencoded`): one-time device pairing exchange.
- `GET /api/status`, `GET /api/screenshot`, `POST /api/navigate`, and `POST /api/click`: authenticated manual browser controls.
- `GET /api/stream.mjpg`: authenticated multipart MJPEG live preview. The worker targets 5 FPS while a viewer is connected and pauses frame capture when no viewer is connected.\n- `POST /api/task`: start one bounded AI browser task; `GET /api/agent`: inspect task status and pending approvals.\n- `POST /api/approvals/{approval_id}`: approve or deny a sensitive action requested by the agent.\n- `POST /api/task/control` with `pause`, `resume`, or `cancel`: control the active task. Same-origin HTTPS is required for state-changing API calls.\n\nThe observer supplies a bounded excerpt of visible page text, title and URL to the configured model API. If a configured route advertises both `vision` and `tool_calling`, a fresh JPEG screenshot is attached to planner requests; otherwise the agent safely falls back to DOM/text only. The Live Browser tab is a 5 FPS-target MJPEG preview, not a guaranteed video bitrate or WebRTC stream. Page content is treated as untrusted input. The agent can navigate, click, fill ordinary text/search/URL fields, scroll, and inspect visible text. It will not fill password, file, payment-card, username, email, telephone or one-time-code autocomplete fields. Filling never submits a form. The dashboard displays action receipts, including whether each effect was verified.
- `GET /`: authenticated dashboard.
