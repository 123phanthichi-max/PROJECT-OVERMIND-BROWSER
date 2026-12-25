# Upstream failure catalogue

Status snapshot checked on 2026-12-25. GitHub issue state can change; re-check before each release. "Open" means the issue is open upstream, not proof that every report reproduces on every version.

## Playwright

| Issue | Upstream state | Reported failure | OVERMIND-BROWSER defense |
|---|---|---|---|
| [#44977](https://github.com/microsoft/playwright/issues/44977) | Open | Child-frame navigation wait can hang in an extension-opened tab; regression reported in 1.66. | Track page and frame identities independently; use bounded waits; classify detached/unknown frame states; add Chromium regression fixture. |
| [#44932](https://github.com/microsoft/playwright/issues/44932) | Open | Assertion/race during fast local-frame to OOPIF transitions and session disposal. | Never retain stale frame handles across transitions; reacquire by current frame identity; make frame teardown idempotent. |
| [#44987](https://github.com/microsoft/playwright/issues/44987) | Open | AI snapshot waits for a lazy iframe that has not loaded. | Snapshot only currently available frames by default; optional bounded wait for a named frame. |
| [#44287](https://github.com/microsoft/playwright/issues/44287) | Closed | Chromium navigation can fail to return when a newer service worker takes over. | Use deadline-based navigation, capture current URL/worker diagnostics, and do not blindly repeat a potentially committed navigation. Closed issue is not assumed to mean Chromium behavior is universally fixed. |

## Browser Use

| Issue | Upstream state | Reported failure | OVERMIND-BROWSER defense |
|---|---|---|---|
| [#4798](https://github.com/browser-use/browser-use/issues/4798) | Open | No robust pause/takeover API while a tool call is executing. | Planned task state machine with cooperative pause, cancellation and resume checkpoints. |
| [#5293](https://github.com/browser-use/browser-use/issues/5293) | Open | Request for governance, budgets and defenses against sensitive-data exfiltration. | Atomic action/navigation budgets and pre-action policy are in the initial core; network egress inspection and approval remain required. |
| [#6732](https://github.com/browser-use/browser-use/issues/6732) | Open | Click retry can bypass the rule against forcing a covered target. | Planned hit-target/overlay check; never use force-click as silent fallback. |
| [#6173](https://github.com/browser-use/browser-use/issues/6173) | Open | Mouse-release error can mask the original mouse-press failure. | Preserve primary and cleanup errors separately in action diagnostics. |
| [#6635](https://github.com/browser-use/browser-use/issues/6635) | Open | Accessibility state includes unreachable/off-screen controls and truncation can hide useful targets. | Planned viewport + scroll-container reachability metadata and explicit truncation notice. |
| [#5137](https://github.com/browser-use/browser-use/issues/5137) | Open | Proposal for structured evidence distinguishing no-op from changed actions. | Initial immutable ActionReceipt separates executed from verified; richer evidence schema remains planned. |

## Skyvern

| Issue | Upstream state | Reported failure | OVERMIND-BROWSER defense |
|---|---|---|---|
| [#8577](https://github.com/Skyvern-AI/skyvern/issues/8577) | Open | Blocked-host gate covers agent navigation but can miss page-initiated redirects, history navigation and adopted popups. | Initial URL policy is explicitly limited to agent-issued navigation; page/network enforcement must be a separate layer. |
| [#9315](https://github.com/Skyvern-AI/skyvern/issues/9315) | Open | ActionBlock may complete although its only action failed with a tolerated error. | Initial ActionReceipt only counts verified effects as success; task-level completion gate still needs implementation. |
| [#10293](https://github.com/Skyvern-AI/skyvern/issues/10293) | Open | Task may report completed while output is missing. | Planned final-result invariant: completion requires a durable, non-empty result artifact or an explicit valid empty-result contract. |
| [#10192](https://github.com/Skyvern-AI/skyvern/issues/10192) | Open | Live view/compositor freezes after a same-origin redirect in a reported Chromium configuration. | Health monitor, heartbeat and bounded reconnect/recreate are planned; underlying Chromium defect may remain external. |
| [#8225](https://github.com/Skyvern-AI/skyvern/issues/8225) | Open | Interactive CDP sessions lack complete clipboard, editing-shortcut and text-selection behavior. | CDP backend will expose capability detection and explicit unsupported-operation errors; Playwright remains primary. |

## BrowserGym

| Issue | Upstream state | Reported failure | OVERMIND-BROWSER defense |
|---|---|---|---|
| [#321](https://github.com/ServiceNow/BrowserGym/issues/321) | Open | Click/PDF interaction problems. | Distinguish PDF viewer navigation from a completed file download; verify download event and artifact. |
| [#375](https://github.com/ServiceNow/BrowserGym/issues/375) | Open | Coordinate action space does not reliably interact with some controls, including native dropdowns. | Prefer semantic select_option for native selects; coordinate backend must report unsupported OS-level popup interactions. |
| [#344](https://github.com/ServiceNow/BrowserGym/issues/344) | Open | Nested scrolling and scroll_at behavior need deeper handling. | Planned scroll-container discovery and post-scroll visibility verification. |
| [#392](https://github.com/ServiceNow/BrowserGym/issues/392) | Open | Benchmark task may be marked successful after selecting a non-maximum card. | Task-specific postcondition/evaluator must verify the actual goal, not merely action completion. |
| [#412](https://github.com/ServiceNow/BrowserGym/issues/412) | Open | Averaged evaluator score can grant partial credit to failed tasks where benchmark expects task-level success. | Separate diagnostic score from binary task completion; never infer completion from partial reward alone. |

## Coverage status

- **Implemented in the initial core:** atomic action/navigation budgets, URL policy for agent-issued navigation, heuristic outbound-text signal scan, repeated-action guard, action receipts, verified navigation result.
- **Partially addressed:** action evidence; the receipt schema exists, but click-specific postconditions and task completion invariants are not wired yet.
- **Designed, not implemented:** frame/page registry, iframe/OOPIF race recovery, browser health monitor, popup adoption, pause/resume, download/PDF artifact verification, nested scrolling, native-select fallback, full CDP and vision backends, network egress controls.
- **Not fully solvable in this project alone:** Chromium engine defects, OS-native popups, browser compositor bugs, arbitrary site-side JavaScript behavior. The goal is bounded failure detection, isolation, truthful status and safe recovery.

## Acceptance rule

A failure class is considered covered only after a regression test reproduces the failure mode and passes against the OVERMIND-BROWSER defense. Documentation or a green unit-test suite alone does not establish end-to-end coverage.
