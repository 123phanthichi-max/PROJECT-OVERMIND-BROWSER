# Cognition and performance layer

This branch adds a provider-neutral foundation for the next OVERMIND browser-agent stages.

## Components

- `PerformanceMonitor`: thread-safe counters, bounded latency samples, percentiles and token totals.
- `VisualReactionEngine`: hashes DOM/page/frame observations and emits lightweight change signals. After each completed action, dispatch paths feed the resulting page snapshot into it.
- `FramePerceptionLoop`: independently consumes fresh frames while an agent task is active, detects byte-level frame changes, and records frame/stale/error counters without waiting for a model turn. It never calls a model or executes actions.
- `VisualStateExtractor`: on changed frames only, performs a vision-capable model call no more often than every 3 seconds and at most 6 times per task. It returns bounded JSON scene observations (entities, normalized screen coordinates, objectives, hazards and attention), not action proposals.
- `VisualEntityTracker`: optional local point-feature tracking between semantic observations. It uses small grayscale templates from fresh model-estimated entity centers, runs on incoming frames without additional model calls, and is bounded by frame age, track age, drift, confidence, entity count and a mandatory re-anchor interval. Pillow is optional at runtime (`pip install -e '.[vision]'`); without it, tracking stays disabled while the rest of the agent continues.
- `ActionPredictor`: suggests repeated state-to-action patterns from verified history. Every suggestion explicitly requires model confirmation; nothing is auto-executed.
- `VisualMemory`: bounded TTL event memory. It stores short summaries and fingerprints, not screenshots or raw page text, and redacts common secret-shaped values.
- `MultiAgentCoordinator`: bounded observer/planner/critic role runner. Role outputs are proposals only and are not connected to browser execution.
- `SelfEvaluator`: evaluates action receipts conservatively. An unverified receipt cannot be upgraded to success.

## Dashboard

The authenticated dashboard adds a separate **Hiệu năng** tab and `GET /api/performance`. It reports model/action latency, call/action counters, token totals, and live-stream frame/client metadata. The endpoint requires the existing paired session cookie and does not expose provider configuration or secrets.

Polling runs only while the performance tab is visible. The endpoint does not trigger screenshots, model calls, or browser actions.

## Current limitations

- The independent loop detects JPEG byte changes at the browser stream's capture cadence (target 8 FPS); it does not itself understand objects. The separate `VisualStateExtractor` can identify visible entities and scene details, but only when a configured route advertises vision capability. Its output is model-generated, unverified and may be wrong; coordinates are approximate normalized screen positions. It is rate-limited to 3-second intervals and 6 calls per task, and does not use OCR or image embeddings locally.
- Local tracking follows existing image patches; it does not recognize or rediscover objects. Tracks are approximate and unverified, are discarded on low match score, stale frames, excessive drift or age, and are never passed to the deterministic reflex executor. The planner may receive a fresh track snapshot as uncertain evidence only. Periodic semantic extraction must re-anchor it.
- Prediction is a conservative frequency-based hint, not an autonomous policy.
- Multi-agent role handlers are pluggable but no extra model calls are enabled by default. This avoids multiplying token usage or creating conflicting browser actions.
- Performance data is in-memory and resets when the server restarts.
- CPU/RAM sampling and live Inferway SSE verification remain separate follow-up work. The dashboard only reports values actually measured by this server.

## Safety invariants

- No component in this module has a browser-control dependency.
- Visual state is observation-only, marked unverified, and never directly executes or authorizes browser actions.
- Predictions and multi-agent proposals are never executed by these components.
- Existing approval gates, URL checks, action budgets and receipt semantics remain authoritative.
- Memory is bounded by capacity and TTL and does not retain raw screenshots.


## Deterministic reflex proposal layer

- `VisualReflexPolicy` proposes one brief escape movement when a fresh visual state contains a high-confidence player and nearby high-confidence hazard.
- `AgentOrchestrator._execute_reflex_proposal` is now the bounded executor: it is enabled only for explicitly game-like task intents, checks that the task session is still running, enforces the action-step budget, revalidates the proposal with the regular `key_sequence` validator, checks the loop guard, and dispatches through the existing browser adapter while sharing the streamed-action lock.
- The visual frame timestamp is captured before extraction; if model inference takes too long, the 500 ms freshness limit causes the proposal to be discarded rather than acting on stale geometry.
- Manual pause, stale observations, low-confidence geometry, distant hazards, cooldown violations, and burst limits all suppress dispatch. Proposals expire after 350 ms by default.
- Dispatch is not proof of effect. Receipts remain unverified unless the normal evaluator sees an explicitly verified postcondition. A verified result resets the reflex burst.
- The first policy is intentionally narrow: it does not infer arbitrary goals, click entities, trust free-form visual instructions, or run a model on every frame.
