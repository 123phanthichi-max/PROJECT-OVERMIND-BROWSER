# PROJECT-OVERMIND-BROWSER

Fault-aware hybrid browser control engine for PROJECT-OVERMIND.

The project is being built around a strict rule: **a browser command returning is not proof that the requested effect happened.** Actions produce receipts, and only independently verified effects are marked successful.

## Current foundation

- Playwright-first control adapter with optional dependency.
- CDP and vision are planned as additional backends, not mandatory dependencies.
- Immutable action receipts with verified / unverified / failed / blocked states.
- Atomic per-session action and navigation budgets.
- Repeated-action circuit breaker.
- Cooperative pause/resume/cancel task-session state machine.
- Fresh page/frame registry that avoids reusing detached frame handles.
- Browser failure classification and bounded recovery recommendations.
- Pre-action URL scope policy and conservative sensitive-text signal scan.
- Failure coverage matrix and architecture notes.
- GitHub Actions unit-test workflow.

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

## Research and design

- [Upstream failure catalogue](docs/UPSTREAM_FAILURES.md)
- [Failure coverage matrix](docs/FAILURE_COVERAGE.md)
- [Architecture and retry rules](docs/ARCHITECTURE.md)

The matrix maps failure classes found while studying Playwright, Browser Use, Skyvern and BrowserGym to defenses and regression tests.

## InstaBox Android connection

The Android app now has a dark pairing screen for an InstaBox-hosted endpoint. The server prototype provides a health endpoint and a cookie-authenticated dashboard. It deliberately does not claim that browser actions work yet.

Quick setup: install the project in the InstaBox machine with `python -m pip install -e .`, start it with `overmind-browser`, then publish port `8765` as a **private HTTPS port**. Use the private URL/token provided by InstaBox plus the pairing code printed by the server in the APK. Full instructions: [InstaBox setup](docs/INSTABOX_SETUP.md).

The app does not need an InstaBox account API key or machine ID. Never use a public unauthenticated port for browser control, and do not share the private URL or pairing code.

## Important limitations

This is an initial hardened core, **not yet a complete browser agent**. The page/frame registry, browser health monitor, CDP backend, vision/input backend, download manager, human takeover/resume, network egress enforcement and full browser integration suite are still planned.

The URL policy only gates navigation requested through this adapter. It is not a complete security boundary against page-initiated redirects, scripts, service workers or form submissions. Sensitive-data scanning is heuristic and must not be treated as comprehensive DLP.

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

The `Android APK` workflow builds the debug APK on pushes, pull requests, and manual dispatch. Download the `overmind-browser-debug-apk` artifact from the workflow run.

This first APK is a remote-dashboard shell, not yet a complete browser-control client. The current authenticated dashboard/API is a connection prototype. Browser action endpoints, screenshots/streaming, and the mobile control protocol still need to be implemented and integration-tested. Debug APKs are unsigned for Play Store distribution.
