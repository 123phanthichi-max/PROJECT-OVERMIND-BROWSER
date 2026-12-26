# Hardened hybrid architecture

## Layers

1. Orchestrator adapter: receives bounded task requests and cancellation.
2. Browser registry: owns browser, contexts, pages, frames, downloads and popup events.
3. Control backends:
   - Playwright is the default semantic/DOM backend.
   - CDP is an optional Chromium integration backend for an existing browser session.
   - Vision/input is an observation fallback for canvas or inaccessible UI, not the default click path. Vision-capable provider routes receive a fresh JPEG screenshot alongside DOM text.
4. Reflex engine: observes state, selects an action, checks the receipt, and chooses bounded recovery. A deterministic Fast Decision observer labels changed, stable, loading and common error states; it never executes browser actions.
5. Governance: action budgets, URL scope, sensitive-value checks, user approval gates and audit log.
6. Artifact store: screenshots, downloads, traces and logs stored outside conversational state.

## Agent orchestration

The current orchestrator composes the provider router, page observer, strict tool validator, approval callback, browser adapter, receipt collector and loop guard. The authenticated HTTP server now starts background tasks, exposes task status, and waits for explicit approval decisions through the dashboard. The browser worker owns all Playwright calls on its dedicated thread; the async agent facade crosses that boundary through its job queue. The first tool surface is intentionally narrow: navigation, CSS-selector click and page-state observation. It does not expose arbitrary code execution, shell access, uploads or downloads.

The model proposes tool calls but never executes them directly. Each call is validated against a fixed schema; sensitive-looking click selectors are held for a human approval callback. The approval callback must return true before the browser side effect begins. The selector heuristic is not a security boundary, so deployments should add a stronger action classification layer before exposing broad autonomous tasks.

Limits apply to browser action steps and model turns. Session checkpoints support cooperative pause and cancellation. Tool results are returned to the model with the original receipt status. An unverified click remains unverified even if the model says otherwise.

## Action lifecycle

proposed -> policy_checked -> budget_reserved -> executed -> observed -> verified | unverified | failed

An action being executed is not proof that its intended effect happened. An unverified action must not be silently promoted to success.

## Retry rules

- Read-only observations may be retried within a small deadline.
- Navigation may be retried only after checking the current URL and whether the first attempt already committed.
- Form submission, purchases, messages, deletion and other non-idempotent actions are never blindly retried.
- If the page changes unexpectedly, pause and request a fresh observation.
- On repeated identical action/state fingerprints, stop and return a diagnostic receipt.

## Browser health

Classify failures separately: selector timeout, navigation timeout, detached frame, closed page, disconnected browser, target crash, and policy denial. Recovery should recreate only the smallest failed scope (frame/page/context/browser) and preserve evidence.

## Security boundary

An agent-side URL allowlist only constrains agent-issued navigation. It does not prevent page JavaScript, redirects, service workers or form auto-submission from making requests. Network egress interception and explicit approval for sensitive outbound data are separate controls.

## Live Browser preview

The authenticated dashboard exposes `GET /api/stream.mjpg` as a multipart MJPEG stream. The browser worker captures JPEG frames only while one or more stream clients are connected, targeting a 200 ms capture interval (about 5 FPS before host/page overhead). HTTP handlers read a lock-protected latest-frame cache and never call Playwright directly, so slow viewers do not build an unbounded screenshot job queue. The worker remains the sole owner of Playwright. Frame capture pauses while the worker is busy executing a browser job and resumes when the queue becomes idle. This is a low-latency preview, not WebRTC or a guaranteed real-time video transport.

## Visual planner input and fast decisions

When at least one configured route advertises both `vision` and `tool_calling`, the orchestrator captures a fresh JPEG and attaches it to the next planner request using the provider-neutral `ImageInput` contract. If no eligible route exists or capture fails, the agent degrades to the existing DOM/text observer. The local Fast Decision classifier provides lightweight page-state hints; it cannot click, type, navigate, submit forms, or override human approval. The model remains responsible for complex planning, and the existing tool validation, URL policy, action budget, loop guard and approval checks remain in force.
