"""Single-threaded Playwright worker for authenticated, user-directed browser control."""
from __future__ import annotations

import base64
import ipaddress
import math
import queue
import socket
import threading
import time
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import ActionReceipt, ActionStatus, BrowserSnapshot


def _capture_jpeg(cdp_session, quality: int = 60) -> bytes:
    """Capture the current Chromium viewport through CDP's fast JPEG path."""
    result = cdp_session.send("Page.captureScreenshot", {
        "format": "jpeg", "quality": quality, "fromSurface": True,
        "captureBeyondViewport": False, "optimizeForSpeed": True,
    })
    return base64.b64decode(result["data"])


@dataclass
class _Job:
    name: str
    payload: dict
    future: Future
    expires_at: float | None = None
    enqueued_at: float = 0.0


def public_http_url(url: str) -> tuple[bool, str]:
    """Fail-closed URL check for direct hosts and DNS answers.

    This is defense in depth, not a substitute for network-level egress controls.
    """
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False, "Only absolute HTTP(S) URLs are allowed."
        host = parsed.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith((".localhost", ".local")):
            return False, "Local hostnames are blocked."
        try:
            direct = ipaddress.ip_address(host)
            addresses = [direct]
        except ValueError:
            answers = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                         type=socket.SOCK_STREAM)
            addresses = list({ipaddress.ip_address(item[4][0]) for item in answers})
        if not addresses or any(not address.is_global for address in addresses):
            return False, "Host resolves to a non-public IP address."
        return True, "Public HTTP(S) URL."
    except (ValueError, OSError, socket.gaierror):
        return False, "URL could not be safely resolved."


class BrowserWorker:
    """Owns Playwright on one thread because its sync API is thread-affine."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[_Job | None] = queue.Queue(maxsize=64)
        self._queue_rejected = 0
        self._queue_wait_total_ms = 0.0
        self._queue_wait_samples = 0
        self._queue_wait_max_ms = 0.0
        self._thread = threading.Thread(target=self._run, name="overmind-browser", daemon=True)
        self._ready = threading.Event()
        self._state = {"available": False, "running": False, "url": "", "title": "",
                       "error": "Browser engine has not started."}
        self._stream_condition = threading.Condition()
        self._stream_clients = 0
        self._latest_frame = b""
        self._latest_frame_at = 0.0
        self._frame_sequence = 0
        self._stream_frame_times = deque(maxlen=60)
        self._stream_send_times = deque(maxlen=60)
        self._stream_frame_age_samples = deque(maxlen=120)
        self._stream_skipped_frames = 0
        self._stream_stats = {
            "fps": 0.0, "frames": 0, "capture_errors": 0,
            "capture_ms": 0.0, "frame_gap_ms": 0.0, "frame_bytes": 0,
            "send_fps": 0.0, "send_ms": 0.0, "send_max_ms": 0.0,
            "send_frames": 0, "send_bytes_total": 0,
        }
        self._thread.start()
        self._ready.wait(timeout=8)

    def _run(self) -> None:
        playwright = browser = page = cdp_session = None
        held_keys: dict[str, float] = {}
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            cdp_session = context.new_cdp_session(page)
            cdp_session.send("Page.enable")
            page.route("**/*", self._route_guard)
            self._state.update(available=True, running=True, error="")
            try:
                started = time.monotonic()
                frame = _capture_jpeg(cdp_session, quality=60)
                self._publish_frame(frame, time.monotonic(), time.monotonic() - started)
            except Exception:
                pass
        except Exception as exc:
            self._state.update(available=False, running=False,
                               error=f"{type(exc).__name__}: {exc}")
        self._ready.set()
        next_capture_at = 0.0
        capture_interval = 1.0 / 8.0
        while True:
            if page is not None:
                for held_key, release_at in list(held_keys.items()):
                    if time.monotonic() >= release_at:
                        try: page.keyboard.up(held_key)
                        except Exception: pass
                        held_keys.pop(held_key, None)
            with self._stream_condition:
                viewers = self._stream_clients
            if viewers and page is not None and cdp_session is not None and self._state["available"]:
                now = time.monotonic()
                if now >= next_capture_at:
                    started = now
                    try:
                        frame = _capture_jpeg(cdp_session, quality=60)
                        finished = time.monotonic()
                        self._publish_frame(frame, finished, finished - started)
                    except Exception:
                        with self._stream_condition:
                            self._stream_stats["capture_errors"] += 1
                    next_capture_at = started + capture_interval
                    finished_at = time.monotonic()
                    if next_capture_at <= finished_at:
                        next_capture_at = finished_at + capture_interval
                wait_for = min(0.20, max(0.001, next_capture_at - time.monotonic()))
            else:
                wait_for = 0.20
            try:
                job = self._jobs.get(timeout=wait_for)
            except queue.Empty:
                continue
            if job is None:
                break
            self._record_queue_wait(max(0.0, (time.monotonic() - job.enqueued_at) * 1000))
            try:
                if job.expires_at is not None and time.monotonic() > job.expires_at:
                    raise TimeoutError("Browser action expired in the queue; stale action discarded.")
                if job.name == "status":
                    result = dict(self._state)
                    result["stream"] = self.stream_stats()
                elif not self._state["available"] or page is None:
                    raise RuntimeError(self._state["error"] or "Browser engine unavailable.")
                elif job.name == "agent_snapshot":
                    from hashlib import sha256
                    try:
                        body = page.locator("body").inner_text(timeout=1500)
                    except Exception:
                        body = ""
                    fingerprint = sha256(body[:12000].encode("utf-8")).hexdigest() if body else ""
                    result = BrowserSnapshot(url=str(page.url), title=page.title(),
                        dom_fingerprint=fingerprint, frame_count=len(page.frames), page_text=body[:12000])
                elif job.name in {"agent_navigate", "agent_click", "agent_type", "agent_scroll", "agent_key_press", "agent_key_down", "agent_key_up", "agent_key_sequence", "agent_canvas_click"}:
                    from hashlib import sha256

                    from .verification import executed_unverified, verify_navigation
                    def snapshot_now():
                        try:
                            body = page.locator("body").inner_text(timeout=1500)
                        except Exception:
                            body = ""
                        fingerprint = sha256(body[:12000].encode("utf-8")).hexdigest() if body else ""
                        return BrowserSnapshot(url=str(page.url), title=page.title(),
                            dom_fingerprint=fingerprint, frame_count=len(page.frames), page_text=body[:12000])
                    before = snapshot_now()
                    try:
                        if job.name == "agent_navigate":
                            url = str(job.payload.get("url", ""))
                            allowed, reason = public_http_url(url)
                            if not allowed:
                                raise PermissionError(reason)
                            page.goto(url, wait_until="domcontentloaded", timeout=20000)
                            after = snapshot_now()
                            result = verify_navigation(before, after, url)
                        elif job.name == "agent_click":
                            selector = str(job.payload.get("selector", ""))[:500]
                            if not selector:
                                raise ValueError("A CSS selector is required.")
                            page.locator(selector).click(timeout=8000)
                            after = snapshot_now()
                            result = executed_unverified("click", before, after)
                        elif job.name == "agent_type":
                            selector = str(job.payload.get("selector", ""))[:500]
                            value = str(job.payload.get("text", ""))[:4000]
                            if not selector:
                                raise ValueError("A CSS selector is required.")
                            locator = page.locator(selector)
                            metadata = locator.evaluate("""el => ({
                                tag: el.tagName.toLowerCase(),
                                type: (el.getAttribute('type') || '').toLowerCase(),
                                contenteditable: el.isContentEditable,
                                disabled: !!el.disabled,
                                readOnly: !!el.readOnly,
                                autocomplete: (el.getAttribute('autocomplete') || '').toLowerCase()
                            })""")
                            allowed_types = {"", "text", "search", "url"}
                            if (metadata["disabled"] or metadata["readOnly"] or
                                metadata["autocomplete"] in {"current-password", "new-password", "one-time-code", "username", "email", "tel"} or
                                metadata["autocomplete"].startswith("cc-") or
                                not (metadata["tag"] == "textarea" or metadata["contenteditable"] or
                                     (metadata["tag"] == "input" and metadata["type"] in allowed_types))):
                                raise PermissionError("Only enabled, ordinary text/search/URL fields can be filled.")
                            locator.fill(value, timeout=8000)
                            after = snapshot_now()
                            result = executed_unverified("type_text", before, after)
                        elif job.name == "agent_scroll":
                            direction = job.payload.get("direction")
                            amount = job.payload.get("amount")
                            if direction not in {"up", "down"} or not isinstance(amount, int) or isinstance(amount, bool) or not 1 <= amount <= 1000:
                                raise ValueError("Invalid scroll direction or amount.")
                            page.mouse.wheel(0, amount if direction == "down" else -amount)
                            after = snapshot_now()
                            result = executed_unverified("scroll", before, after)
                        elif job.name == "agent_canvas_click":
                            x, y = job.payload.get("x"), job.payload.get("y")
                            if (not isinstance(x, (int, float)) or isinstance(x, bool) or
                                not isinstance(y, (int, float)) or isinstance(y, bool) or
                                not 0 <= x <= 1 or not 0 <= y <= 1):
                                raise ValueError("Canvas coordinates must be numbers from 0 to 1.")
                            canvas = page.locator("canvas:visible").first
                            canvas.wait_for(state="visible", timeout=1000)
                            bounds = canvas.bounding_box()
                            if not bounds or bounds["width"] <= 0 or bounds["height"] <= 0:
                                raise RuntimeError("No visible canvas with usable bounds was found.")
                            page.mouse.click(bounds["x"] + min(0.999, max(0.001, x)) * bounds["width"],
                                             bounds["y"] + min(0.999, max(0.001, y)) * bounds["height"])
                            after = snapshot_now()
                            result = executed_unverified("canvas_click", before, after)
                        elif job.name == "agent_key_sequence":
                            steps = job.payload.get("steps")
                            allowed_movement = {"ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "w", "a", "s", "d", "Space"}
                            if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
                                raise ValueError("A movement sequence requires 1-8 steps.")
                            total_ms = 0
                            for step in steps:
                                if not isinstance(step, dict) or set(step) != {"keys", "hold_ms"}:
                                    raise ValueError("Each movement step requires keys and hold_ms.")
                                keys, hold_ms = step["keys"], step["hold_ms"]
                                if (not isinstance(keys, list) or not 1 <= len(keys) <= 4 or
                                    any(not isinstance(key, str) or key not in allowed_movement for key in keys) or
                                    len(set(keys)) != len(keys)):
                                    raise ValueError("Only unique arrow/WASD/Space keys are accepted.")
                                if not isinstance(hold_ms, int) or isinstance(hold_ms, bool) or not 30 <= hold_ms <= 500:
                                    raise ValueError("Each movement hold must be 30-500 ms.")
                                total_ms += hold_ms
                            if total_ms > 2000:
                                raise ValueError("Movement sequence exceeds the 2000 ms limit.")
                            for held_key in list(held_keys):
                                try: page.keyboard.up(held_key)
                                except Exception: pass
                                held_keys.pop(held_key, None)
                            for step in steps:
                                keys = step["keys"]
                                pressed = []
                                try:
                                    for key in keys:
                                        page.keyboard.down(key)
                                        pressed.append(key)
                                    time.sleep(step["hold_ms"] / 1000)
                                finally:
                                    for key in reversed(pressed):
                                        try: page.keyboard.up(key)
                                        except Exception: pass
                            after = snapshot_now()
                            result = executed_unverified("key_sequence", before, after)
                        else:
                            key = job.payload.get("key")
                            allowed = {"ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space", "Enter", "Escape", "Shift", "Control", "Alt", "Tab", "Backspace", "Delete", "Home", "End", "PageUp", "PageDown"}
                            if not isinstance(key, str) or not (key in allowed or (len(key) == 1 and key.isalnum())):
                                raise ValueError("Unsupported keyboard key.")
                            if job.name == "agent_key_press":
                                page.keyboard.press(key)
                            elif job.name == "agent_key_down":
                                hold_ms = job.payload.get("hold_ms")
                                if not isinstance(hold_ms, int) or isinstance(hold_ms, bool) or not 50 <= hold_ms <= 1200:
                                    raise ValueError("hold_ms must be an integer from 50 to 1200.")
                                page.keyboard.down(key)
                                held_keys[key] = time.monotonic() + hold_ms / 1000
                            else:
                                page.keyboard.up(key)
                                held_keys.pop(key, None)
                            after = snapshot_now()
                            result = executed_unverified(job.name.removeprefix("agent_"), before, after)
                        self._state.update(url=str(page.url), title=page.title(), error="")
                    except Exception as exc:
                        after = snapshot_now()
                        action_name = {
                            "agent_navigate": "navigate", "agent_click": "click",
                            "agent_type": "type_text", "agent_scroll": "scroll",
                            "agent_key_press": "key_press", "agent_key_down": "key_down", "agent_key_up": "key_up",
                            "agent_key_sequence": "key_sequence", "agent_canvas_click": "canvas_click",
                        }[job.name]
                        result = ActionReceipt(
                            action=action_name,
                            status=ActionStatus.FAILED, action_completed=False,
                            effect_verified=False, before=before, after=after,
                            reason=f"{type(exc).__name__}: {exc}")
                elif job.name == "navigate":
                    url = str(job.payload.get("url", ""))
                    allowed, reason = public_http_url(url)
                    if not allowed:
                        raise PermissionError(reason)
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    result = {"url": page.url, "title": page.title(), "status": "loaded"}
                    self._state.update(url=page.url, title=page.title(), error="")
                elif job.name == "click":
                    selector = str(job.payload.get("selector", ""))[:500]
                    if not selector:
                        raise ValueError("A CSS selector is required.")
                    page.locator(selector).click(timeout=8000)
                    result = {"url": page.url, "title": page.title(),
                              "status": "executed_unverified"}
                    self._state.update(url=page.url, title=page.title())
                elif job.name == "screenshot":
                    result = page.screenshot(type="png", full_page=False)
                elif job.name == "agent_screenshot":
                    result = (_capture_jpeg(cdp_session, quality=60) if cdp_session is not None
                              else page.screenshot(type="jpeg", quality=60,
                                                   animations="disabled", full_page=False))
                else:
                    raise ValueError("Unknown browser command.")
                job.future.set_result(result)
            except Exception as exc:
                self._state["error"] = f"{type(exc).__name__}: {exc}"
                job.future.set_exception(exc)
        try:
            if page is not None:
                for held_key in list(held_keys):
                    try: page.keyboard.up(held_key)
                    except Exception: pass
                held_keys.clear()
            if browser:
                browser.close()
            if playwright:
                playwright.stop()
        except Exception:
            pass

    @staticmethod
    def _route_guard(route) -> None:
        allowed, _ = public_http_url(route.request.url)
        if allowed:
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def call(self, name: str, payload: dict | None = None, timeout: float = 25,
             queue_ttl: float | None = 5.0):
        if not self._thread.is_alive():
            raise RuntimeError("Browser worker is not running.")
        future: Future = Future()
        expires_at = time.monotonic() + queue_ttl if queue_ttl is not None else None
        try:
            self._jobs.put_nowait(_Job(name, payload or {}, future, expires_at, time.monotonic()))
        except queue.Full:
            self._queue_rejected += 1
            raise RuntimeError("Browser action queue is full; action rejected.") from None
        return future.result(timeout=timeout)

    def _record_queue_wait(self, wait_ms: float) -> None:
        """Record time spent waiting in the single-threaded browser job queue."""
        with self._stream_condition:
            self._queue_wait_total_ms += wait_ms
            self._queue_wait_samples += 1
            self._queue_wait_max_ms = max(self._queue_wait_max_ms, wait_ms)

    def _publish_frame(self, frame: bytes, captured_at: float, capture_seconds: float) -> None:
        with self._stream_condition:
            previous_at = self._latest_frame_at
            self._latest_frame = frame
            self._latest_frame_at = captured_at
            self._frame_sequence += 1
            self._stream_frame_times.append(captured_at)
            elapsed = (self._stream_frame_times[-1] - self._stream_frame_times[0]
                       if len(self._stream_frame_times) >= 2 else 0.0)
            fps = (len(self._stream_frame_times) - 1) / elapsed if elapsed > 0 else 0.0
            self._stream_stats.update({
                "fps": round(fps, 2), "frames": self._stream_stats["frames"] + 1,
                "capture_ms": round(capture_seconds * 1000, 1),
                "frame_gap_ms": round((captured_at - previous_at) * 1000, 1) if previous_at else 0.0,
                "frame_bytes": len(frame),
            })
            self._stream_condition.notify_all()

    def record_stream_delivery(self, frame_bytes: int, elapsed_seconds: float, *,
                               frame_age_ms: float = 0.0, skipped_frames: int = 0) -> None:
        sent_at = time.monotonic()
        with self._stream_condition:
            self._stream_send_times.append(sent_at)
            elapsed = (self._stream_send_times[-1] - self._stream_send_times[0]
                       if len(self._stream_send_times) >= 2 else 0.0)
            send_fps = (len(self._stream_send_times) - 1) / elapsed if elapsed > 0 else 0.0
            send_ms = elapsed_seconds * 1000
            age_samples = getattr(self, "_stream_frame_age_samples", None)
            if age_samples is not None:
                age_samples.append(max(0.0, frame_age_ms))
            self._stream_skipped_frames = getattr(self, "_stream_skipped_frames", 0) + max(0, skipped_frames)
            ordered_ages = sorted(age_samples) if age_samples else []
            age_p95 = ordered_ages[max(0, math.ceil(len(ordered_ages) * 0.95) - 1)] if ordered_ages else 0.0
            self._stream_stats.update({
                "send_fps": round(send_fps, 2), "send_ms": round(send_ms, 1),
                "send_max_ms": round(max(self._stream_stats["send_max_ms"], send_ms), 1),
                "send_frames": self._stream_stats["send_frames"] + 1,
                "send_bytes_total": self._stream_stats["send_bytes_total"] + frame_bytes,
                "delivered_frame_age_ms": round(max(0.0, frame_age_ms), 1),
                "delivered_frame_age_p95_ms": round(age_p95, 1),
                "skipped_frames": self._stream_skipped_frames,
            })

    def stream_stats(self) -> dict:
        with self._stream_condition:
            jobs = getattr(self, "_jobs", None)
            age_ms = (max(0.0, time.monotonic() - self._latest_frame_at) * 1000
                      if self._latest_frame_at else -1.0)
            return {**self._stream_stats, "clients": self._stream_clients,
                    "sequence": self._frame_sequence, "target_fps": 8,
                    "last_frame_age_ms": round(age_ms, 1),
                    "action_queue_depth": jobs.qsize() if jobs is not None else 0,
                    "action_queue_capacity": jobs.maxsize if jobs is not None else 64,
                    "action_queue_rejected": getattr(self, "_queue_rejected", 0),
                    "action_queue_wait_ms": round(
                        self._queue_wait_total_ms / self._queue_wait_samples, 2
                    ) if getattr(self, "_queue_wait_samples", 0) else 0.0,
                    "action_queue_wait_max_ms": round(
                        getattr(self, "_queue_wait_max_ms", 0.0), 2
                    ),
                    "action_queue_wait_samples": getattr(self, "_queue_wait_samples", 0),
                    "delivered_frame_age_ms": self._stream_stats.get("delivered_frame_age_ms", 0.0),
                    "delivered_frame_age_p95_ms": self._stream_stats.get("delivered_frame_age_p95_ms", 0.0),
                    "skipped_frames": getattr(self, "_stream_skipped_frames", 0)}

    def subscribe_stream(self) -> None:
        with self._stream_condition:
            if self._stream_clients == 0:
                self._stream_frame_times.clear()
                self._stream_send_times.clear()
                if hasattr(self, "_stream_frame_age_samples"):
                    self._stream_frame_age_samples.clear()
                self._stream_skipped_frames = 0
                self._stream_stats.update({
                    "fps": 0.0, "frames": 0, "capture_errors": 0,
                    "capture_ms": 0.0, "frame_gap_ms": 0.0, "frame_bytes": 0,
                    "send_fps": 0.0, "send_ms": 0.0, "send_max_ms": 0.0,
                    "send_frames": 0, "send_bytes_total": 0,
                })
            self._stream_clients += 1
            self._stream_condition.notify_all()

    def unsubscribe_stream(self) -> None:
        with self._stream_condition:
            self._stream_clients = max(0, self._stream_clients - 1)
            if self._stream_clients == 0:
                self._latest_frame = b""
                self._latest_frame_at = 0.0

    def wait_for_frame(self, after_sequence: int, timeout: float = 2.0):
        deadline = time.monotonic() + timeout
        with self._stream_condition:
            while self._frame_sequence <= after_sequence and self._stream_clients:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._stream_condition.wait(remaining)
            if not self._latest_frame or self._frame_sequence <= after_sequence:
                return None
            return self._frame_sequence, self._latest_frame, self._latest_frame_at

    # Compatibility wrappers for older dashboard clients.
    def start_stream(self) -> None:
        self.subscribe_stream()

    def stop_stream(self) -> None:
        self.unsubscribe_stream()

    def latest_frame(self):
        with self._stream_condition:
            return self._latest_frame or None, self._frame_sequence, self._latest_frame_at

    def fresh_frame(self, max_age_ms: float = 500.0) -> bytes | None:
        """Return the newest captured JPEG only when it is recent enough."""
        if max_age_ms < 0:
            raise ValueError("max_age_ms cannot be negative.")
        with self._stream_condition:
            if not self._latest_frame or not self._latest_frame_at:
                return None
            age_ms = max(0.0, (time.monotonic() - self._latest_frame_at) * 1000)
            if age_ms > max_age_ms:
                return None
            return self._latest_frame

    def close(self) -> None:
        self._jobs.put(None)
        self._thread.join(timeout=5)
