# Failure coverage plan

This project targets failure classes observed in Playwright, Browser Use, Skyvern and BrowserGym. It does not claim to repair bugs inside Chromium, operating systems, websites, or upstream projects.

| Failure class | Defensive mechanism | Required regression test |
|---|---|---|
| Iframe/OOPIF detach and attach races | Frame registry keyed by stable frame identity; stale-frame invalidation; bounded reacquisition | Navigate while child frame detaches; no stale handle reuse |
| Extension-created tabs and popup races | Page registry listens for page/popup events; wait for explicit readiness with deadline | Child frame appears before main-frame metadata |
| Browser hang/crash | Health monitor with heartbeat, timeout classification, one bounded recovery attempt | Kill browser process during action |
| False success after failed action | ActionReceipt separates command completion from verified effect | Simulate click exception and tolerated error |
| Unbounded agent loops | Atomic action/navigation budget + LoopGuard + session deadline | Repeated identical action reaches hard stop |
| Unsafe agent navigation | Pre-action URL policy; network-level egress controls are a separate layer | Redirect/meta-refresh to untrusted host |
| Sensitive text submission | Pre-submit content scan and human approval; never claim URL allowlist is DLP | Secret-like value in form field |
| Hidden/off-screen/covered targets | Visibility, hit-target and scroll-container checks before click | Offscreen, overlay, nested scroll container |
| Native select and OS-level popup | DOM select_option path; visual fallback must report limitations | Native select with coordinate action |
| Download/PDF ambiguity | Explicit download event and artifact checksum; PDF viewer is a distinct capability | Navigation to PDF vs actual download |
| Human takeover | Pausable task state, cancellation token, resume checkpoint | Pause during wait, user changes page, resume |
| Network-idle hangs | Prefer bounded DOM-ready + targeted locator waits; never wait indefinitely for networkidle | Long-polling page |
| Popup/tab focus drift | Active-page identity checked before and after each action | Popup opens while action is running |

## Current implementation status

- Implemented: atomic action/navigation budgets, repeated-action guard, URL policy for agent-issued navigation, heuristic outbound-text scan, verified navigation receipt, cooperative session pause/resume/cancel state machine, fresh frame resolution, page registry, basic failure classification.
- Partial: browser health is currently a failure classifier and escalation recommendation; no heartbeat, automatic restart or telemetry loop yet. Page registry handles page lifecycle and fresh frame lookup, but not complete OOPIF event reconciliation.
- Planned: network-level egress enforcement, frame attach/detach event reconciliation, browser restart manager, human-visible takeover UI, downloads/PDF artifact manager, native-select and nested-scroll fallback, CDP and vision adapters, integration tests against real Chromium.

## Release gates

- Unit tests must pass on Python 3.11+.
- Browser integration tests must run against pinned Playwright/Chromium versions.
- Every action returns an immutable receipt; only independently verified effects can be marked successful.
- All waits, retries, action counts and navigation counts are bounded.
- Browser policy checks are not advertised as a complete security boundary. Page-initiated redirects and network egress need separate interception and enforcement.
- Recovery is bounded and observable. Never retry a non-idempotent action blindly.
