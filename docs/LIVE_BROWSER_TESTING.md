# Live Browser and visual-agent preview

This branch adds a first experimental visual-observation path. It is intended for community testing, not production deployment.

## What is included

- A separate **Live Browser** tab in the authenticated dashboard.
- `GET /api/stream.mjpg` serves multipart MJPEG using the existing session cookie.
- The Playwright worker owns screenshot capture. It refreshes a lock-protected latest-frame cache only while a live viewer is connected.
- The initial capture target is 5 FPS (a 200 ms idle interval). Actual FPS depends on CPU load, page complexity, screenshot time and network throughput.
- Vision-capable planner routes receive a fresh JPEG observation alongside the existing bounded DOM/text snapshot.
- The deterministic Fast Decision observer classifies a page as changed, stable, loading, blank or a common error state. It does not execute actions.

## Try it on an InstaBox machine

1. Check out the `feat/hardened-browser-core` branch.
2. Follow [InstaBox setup](INSTABOX_SETUP.md), including the private HTTPS port and one-time pairing code.
3. Configure an LLM route with `text`, `tool_calling` and `vision` capabilities. Provider keys must remain in environment variables on the host, never in the repository or dashboard.
4. Pair the Android app and open the dashboard.
5. Select **Live Browser**. Open a public test page in the **Điều khiển** tab and return to Live Browser to watch it.
6. Submit a read-only task such as: `Open https://example.com and describe the visible page.`. The model should receive both page text and a JPEG frame if the selected route supports vision.

## Verify

Run the unit suite:

```sh
python -m pip install -e ".[test]"
python -m pytest -q
```

For a manual check, verify that:
- `/api/stream.mjpg` returns `multipart/x-mixed-replace` only after pairing.
- `/api/status` includes stream frame counters and the target FPS.
- The frame counter advances while Live Browser is open and stops advancing after the stream is closed.
- A vision-capable route receives an `ImageInput` with MIME type `image/jpeg`.
- A text-only route continues to work without screenshot input.
- Existing approval gates, URL checks, action budgets and loop guards remain active.

## Known limitations

- This is MJPEG, not WebRTC. It is a sequence of JPEG frames over one HTTP response.
- 5 FPS is a target, not a measured guarantee. A busy browser worker pauses frame capture while it executes a browser action.
- The Fast Decision component is deterministic text/DOM-state classification, not a second vision model.
- Screenshots are sent to the configured model provider when vision is enabled. Do not use sensitive pages or enter private data during public testing.
- Browser automation remains experimental. Do not use it for payments, account changes or other consequential actions.
