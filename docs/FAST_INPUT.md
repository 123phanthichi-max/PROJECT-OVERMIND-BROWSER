# Fast input and streaming design

## Why the fast path exists

A screenshot-per-action agent pays for repeated observation, model inference, tool dispatch and browser scheduling. That is a poor fit for interactive pages where several small inputs form one continuous movement.

OVERMIND now exposes a bounded `key_sequence` tool. A planner can describe up to eight short steps in one call. Each step may hold one to four movement keys (arrows, WASD or Space) for 30-500 ms. The total requested hold time is capped at 2 seconds. The browser worker validates the sequence again, releases keys between steps, clears any previously held keys first, and returns one honest unverified action receipt. It does not claim that the game or page accepted the input.

This reduces model round trips and browser queue handoffs. It does not make a slow model fast, guarantee a particular frame rate, or bypass page rendering/network delays.

## Canvas pointer input

The `canvas_click` tool accepts normalized coordinates from 0 to 1 and maps them into the first visible HTML canvas. It never sends arbitrary viewport coordinates and fails closed when no visible canvas with usable bounds exists. The result remains unverified until a later observation or task-specific postcondition confirms the intended effect.

## Research notes

- OpenAI's Skydive announcement describes a continuously streamed desktop video feed rather than a screenshot-request / screenshot-response loop. Its stated goal is to let the model perceive changes while actions are in progress. The announcement also says app rendering and service response times remain limiting factors: https://openai.com/index/meet-skydive/
- The public Freefall project describes a native client connected over WebRTC, but explicitly says it targets an undocumented Skydive protocol and requires a signed-in Codex account with Skydive access. It is not a general provider adapter and is not compatible with ordinary third-party API keys: https://github.com/colonelpanic8/freefall and https://github.com/colonelpanic8/freefall/blob/main/docs/protocol.md
- OpenSkydive describes the complementary local-execution pattern: send a bounded plan once, execute waits and checks locally, then return the result rather than spending a model turn on every small step: https://github.com/Mars-CRM-Agent/OpenSkydive

OVERMIND adopts the public architectural ideas (continuous observation where available, incremental action dispatch, bounded local execution and measured latency) without depending on undocumented Skydive endpoints, private account tokens or reverse-engineered protocols.

## Current boundaries

- The existing Live Browser MJPEG preview is a diagnostic view, not a WebRTC transport and not a model-side continuous video stream. Delivery telemetry now measures the age of each frame when it reaches the server-side stream writer, tracks a rolling p95 frame-age estimate, and counts frames skipped when a slow consumer resumes at the newest available frame. This makes backpressure visible instead of disguising it as a low capture FPS.

- Agent tasks now hold a browser-frame subscription for the duration of the task. The vision adapter first reads the newest JPEG already published by Chromium's shared frame buffer, accepting it only when it is at most 500 ms old; otherwise it falls back to an on-demand screenshot. This removes an avoidable screenshot command from normal vision turns and keeps the model's next observation aligned with the live capture loop.
- This is a continuous **frame feed**, not yet a compressed WebRTC video track and not continuous model inference. The provider still receives an image when the orchestrator makes a model turn; no model call is made for every captured frame. The local Reflex Engine / perception loop remains the next stage.
- WebRTC is a possible remote-preview transport, but it must not be assumed to work through an HTTPS-only port forward. WebRTC media needs a viable ICE path; when direct UDP connectivity is blocked or unavailable, a TURN relay is required. InstaBox's current private HTTPS endpoint does not establish that such a path exists. Keep MJPEG as the working fallback until UDP/TURN reachability is measured on the actual host.
- The current planner still uses provider calls for complex decisions. The key sequence only batches simple, low-risk movement input.
- Sequence output remains `executed_unverified`; a changed screenshot or DOM fingerprint alone is not proof that a task objective succeeded.
- The browser worker remains the sole owner of Playwright. All input is serialized through its job queue. Queue-wait telemetry is recorded independently so queue contention is not mistaken for slow browser execution.
- Sensitive form actions, purchases, account changes and other consequential actions remain outside this movement tool and continue to use the existing approval policy.
- Real-host performance must be measured on the target InstaBox machine. CI tests validate bounded dispatch and validation, not actual game FPS or end-to-end latency.

## Next performance measurements

Record, separately:
1. planner first-token and first-complete-tool latency;
2. first action dispatch latency;
3. browser queue wait (reported as the mean, maximum and sample count) separately from action execution time;\n4. screenshot capture time, frame age at delivery (current and rolling p95), and skipped frames under slow-client backpressure;\n5. time from input dispatch to visible page change.

Do not combine these into one vague "FPS" number. A stream can deliver many frames while the model still reacts slowly, and a fast action can occur while the display is temporarily stale.

## BrowserGym startup error note

The reported `AbstractBrowserTask.__init__() got an unexpected keyword argument 'start_url'` is an adapter/API mismatch, not a Playwright input-speed problem. BrowserGym's base `AbstractBrowserTask` constructor accepts a `seed`; its open-ended environment example passes the starting URL through `gym.make(..., task_kwargs={"start_url": ...})`. Do not instantiate the abstract base class with `start_url`. For a custom task, initialize the base with the seed and navigate the page in the task's `setup(page)` method. This repository's supported production path is the direct Playwright worker and does not depend on BrowserGym, so the BrowserGym-specific runner should not sit in the live input path.

References:
- BrowserGym usage example: https://github.com/ServiceNow/BrowserGym#usage
- BrowserGym API for `AbstractBrowserTask(seed: int)`: https://browsergym.readthedocs.io/latest/core/core.html
- Custom task lifecycle and `setup(page)`: https://browsergym.readthedocs.io/latest/examples/create_custom_task.html
