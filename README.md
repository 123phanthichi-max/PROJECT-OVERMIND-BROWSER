# PROJECT-OVERMIND-BROWSER

Fault-aware hybrid browser control engine for PROJECT-OVERMIND.

The project is being built around a strict rule: **a browser command returning is not proof that the requested effect happened.** Actions produce receipts, and only independently verified effects are marked successful.

## Current foundation

- Playwright-first control adapter, with Playwright running on a dedicated owner thread.
- Chromium CDP is used for fast JPEG viewport capture; this is not yet a pluggable CDP control backend.
- Immutable action receipts with verified / unverified / failed / blocked states.
- Atomic per-session action and navigation budgets.
- Repeated-action circuit breaker.
- Cooperative pause/resume/cancel task-session state machine.
- Fresh page/frame registry that avoids reusing detached frame handles.
- Browser failure classification and bounded recovery recommendations.
- Pre-action URL scope policy and conservative sensitive-text signal scan.
- GitHub Actions unit-test workflow.
- Authenticated MJPEG Live Browser preview with an 8 FPS capture target; actual capture and delivery rates depend on the host and page.
- Agent tasks subscribe to the same latest-frame buffer and reuse a JPEG captured within the last 500 ms for vision turns, falling back to an on-demand screenshot when the live frame is stale. This is a continuous capture feed, not yet WebRTC video or per-frame model inference.
- Capability-gated screenshot input for vision-capable planner routes.
- Deterministic Fast Decision observer for changed, stable, loading and common error states.
- Bounded `key_sequence` input batches arrows/WASD/Space into one browser-worker round trip (up to 8 steps, 2 seconds total), with keys released after every step.
- `canvas_click` converts normalized coordinates into a click inside the first visible HTML canvas only, for canvas-based games and apps.
- Bounded cognition layer: visual change reactions, verified-history action hints, short-term visual event memory, pluggable multi-agent analysis roles and conservative self-evaluation.
- Opt-in visual reflex dispatch for game-like tasks: fresh high-confidence hazard observations can trigger one short validated movement through the normal orchestrator and browser-worker path; stale frames, manual pause, cooldown, burst and action-budget guards remain active.
- Dedicated authenticated performance dashboard with model/action latency, token totals, agent counters and live-stream metadata.

## Install

Python 3.11+:

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

For the Playwright adapter:

```bash
python -m pip install -e ".[browser,test]"
python -m playwright install chromium
```

## Example

```python
from overmind_browser import ActionBudget, URLPolicy
from overmind_browser.playwright_adapter import PlaywrightAdapter

adapter = PlaywrightAdapter(
    page,
    budget=ActionBudget(max_actions=50, max_navigations=8),
    policy=URLPolicy(allowed_hosts={"example.com"}),
)
receipt = await adapter.navigate("https://example.com")
if receipt.success:
    print("Navigation verified")
else:
    print(receipt.status, receipt.reason)
```

A click currently returns `executed_unverified` unless a task-specific postcondition is supplied by a higher layer. This is intentional: it prevents false success.

## Agent orchestrator

The provider-neutral `AgentOrchestrator` runs a bounded observe/plan/act loop through the authenticated task API. The current tool set is:

- Page control: `navigate`, `click`, `type_text`, `scroll`.
- Keyboard: `key_press`, `key_down`, `key_up`.
- Batched movement: `key_sequence`, limited to arrows/WASD/Space, 1-8 steps and 2 seconds of total key-hold time.
- Canvas input: `canvas_click`, using normalized coordinates within the first visible HTML canvas.
- Observation: `get_page_state`.

Unknown tools and malformed arguments are rejected. The orchestrator enforces model-turn and action-step limits, cooperative pause/cancel checkpoints, and repeated action/state detection. Sensitive-looking click selectors and sensitive text entry require explicit human approval; without approval they are not executed. These checks are conservative heuristics, not comprehensive classification or DLP.

The browser worker independently validates movement and canvas inputs. Navigation may be verified against the expected URL; ordinary input receipts remain `executed_unverified` until a later observation or task-specific postcondition verifies the intended effect. The model cannot promote an unverified receipt to success.

## Cognition and performance layer

See [Cognition Engine](docs/COGNITIVE_ENGINE.md) for the visual reaction, prediction, bounded memory, multi-agent role and self-evaluation contracts, plus dashboard telemetry and current limitations.

See [Fast Input and streaming design](docs/FAST_INPUT.md) for movement batching, canvas input, research notes and the latency measurement plan.

## Research and design

- [Upstream failure catalogue](docs/UPSTREAM_FAILURES.md)
- [Failure coverage matrix](docs/FAILURE_COVERAGE.md)
- [Architecture and retry rules](docs/ARCHITECTURE.md)
- [Live Browser community testing guide](docs/LIVE_BROWSER_TESTING.md)
- [Fast Input and streaming design](docs/FAST_INPUT.md)

The matrix maps failure classes found while studying Playwright, Browser Use, Skyvern and BrowserGym to defenses and regression tests.

## InstaBox Android connection

The Android app has a pairing screen for an InstaBox-hosted endpoint. The authenticated dashboard exposes browser navigation, CSS-selector click, text entry, keyboard and canvas input, screenshot capture, bounded AI browser tasks, task monitoring, human approval, and a separate **Live Browser** tab.

Quick setup: run `bash scripts/start_instabox.sh` in the InstaBox machine terminal. It installs the browser extra and Chromium on first start, then starts the server and prints a one-time pairing code. Publish port `8765` as a **private HTTPS port** and enter its URL plus the code in the APK. Full instructions: [InstaBox setup](docs/INSTABOX_SETUP.md).

The app does not need an InstaBox account API key or machine ID. Never use a public unauthenticated port for browser control, and do not share the private URL or pairing code.

## Important limitations

This is an experimental browser-control foundation, **not yet a complete autonomous browser agent**. Automatic browser heartbeat/restart, a pluggable CDP control backend, dedicated vision-driven input backend, download manager, human takeover/resume workflow, host-level network egress enforcement and full real-host integration coverage remain outstanding.

The Playwright worker blocks local/private IP destinations with a DNS/IP guard on navigation and requests. This is defense in depth, not a complete network egress boundary: DNS rebinding and environment-specific network paths still require host/network firewall controls. Sensitive-data scanning is heuristic and must not be treated as comprehensive DLP.

Real-host gameplay and end-to-end performance have not yet been validated. CI tests validate code contracts and bounded dispatch, not actual game success, sustained FPS or input-to-visible-change latency.

See [LICENSE](LICENSE) before reusing code from this repository or integrating third-party projects. No upstream code has been copied into this foundation.

## Android APK

An Android controller shell is available under `app/`. It stores a remote dashboard URL and opens it in a WebView. The browser engine itself remains on a remote host; this avoids pretending desktop Playwright can run unchanged inside an Android APK.

### Build locally

Requirements: JDK 17, Android SDK Platform 35, and Gradle 8.9.

```bash
gradle --no-daemon :app:assembleDebug
```

Output: `app/build/outputs/apk/debug/app-debug.apk`.

### Build with GitHub Actions

The `Android APK` workflow builds the debug APK when Android source files change on a push, or when manually dispatched. Backend-only commits do not trigger APK builds. Download the `overmind-browser-debug-apk` artifact from the workflow run.

The authenticated dashboard can navigate, click a CSS selector, capture a browser screenshot, submit a bounded AI browser task, monitor its progress, approve/deny sensitive actions, and open a separate **Live Browser** tab. Live preview uses an authenticated MJPEG endpoint with an 8 FPS capture target; actual throughput depends on the host and page complexity. Vision-capable routes receive a fresh JPEG observation during planner turns, while routes without vision continue using DOM/text observations. The local Fast Decision observer classifies common page states without making browser actions or bypassing approval gates. Configure provider capabilities and keys as documented in [InstaBox setup](docs/INSTABOX_SETUP.md). CDP control backend, richer action verification, downloads, and end-to-end tests on a real InstaBox machine remain outstanding. Debug APKs are unsigned for Play Store distribution.
