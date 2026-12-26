# Cognition and performance layer

This branch adds a provider-neutral foundation for the next OVERMIND browser-agent stages.

## Components

- `PerformanceMonitor`: thread-safe counters, bounded latency samples, percentiles and token totals.
- `VisualReactionEngine`: hashes DOM/page/frame observations and emits lightweight change signals. After each completed action, dispatch paths feed the resulting page snapshot into it.
- `FramePerceptionLoop`: independently consumes fresh frames while an agent task is active, detects byte-level frame changes, and records frame/stale/error counters without waiting for a model turn. It never calls a model or executes actions.
- `ActionPredictor`: suggests repeated state-to-action patterns from verified history. Every suggestion explicitly requires model confirmation; nothing is auto-executed.
- `VisualMemory`: bounded TTL event memory. It stores short summaries and fingerprints, not screenshots or raw page text, and redacts common secret-shaped values.
- `MultiAgentCoordinator`: bounded observer/planner/critic role runner. Role outputs are proposals only and are not connected to browser execution.
- `SelfEvaluator`: evaluates action receipts conservatively. An unverified receipt cannot be upgraded to success.

## Dashboard

The authenticated dashboard adds a separate **Hiệu năng** tab and `GET /api/performance`. It reports model/action latency, call/action counters, token totals, and live-stream frame/client metadata. The endpoint requires the existing paired session cookie and does not expose provider configuration or secrets.

Polling runs only while the performance tab is visible. The endpoint does not trigger screenshots, model calls, or browser actions.

## Current limitations

- The independent loop currently detects JPEG byte changes at the browser stream's capture cadence (target 8 FPS). This is not semantic vision: it does not identify game objects, positions, health, or threats, and it does not use OCR or image embeddings. The action-triggered page observation remains a separate signal.
- Prediction is a conservative frequency-based hint, not an autonomous policy.
- Multi-agent role handlers are pluggable but no extra model calls are enabled by default. This avoids multiplying token usage or creating conflicting browser actions.
- Performance data is in-memory and resets when the server restarts.
- CPU/RAM sampling and live Inferway SSE verification remain separate follow-up work. The dashboard only reports values actually measured by this server.

## Safety invariants

- No component in this module has a browser-control dependency.
- Predictions and multi-agent proposals are never executed by these components.
- Existing approval gates, URL checks, action budgets and receipt semantics remain authoritative.
- Memory is bounded by capacity and TTL and does not retain raw screenshots.
