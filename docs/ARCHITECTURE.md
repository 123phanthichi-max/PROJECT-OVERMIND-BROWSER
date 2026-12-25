# Hardened hybrid architecture

## Layers

1. Orchestrator adapter: receives bounded task requests and cancellation.
2. Browser registry: owns browser, contexts, pages, frames, downloads and popup events.
3. Control backends:
   - Playwright is the default semantic/DOM backend.
   - CDP is an optional Chromium integration backend for an existing browser session.
   - Vision/input is a fallback for canvas or inaccessible UI, not the default click path.
4. Reflex engine: observes state, selects an action, checks the receipt, and chooses bounded recovery.
5. Governance: action budgets, URL scope, sensitive-value checks, user approval gates and audit log.
6. Artifact store: screenshots, downloads, traces and logs stored outside conversational state.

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
