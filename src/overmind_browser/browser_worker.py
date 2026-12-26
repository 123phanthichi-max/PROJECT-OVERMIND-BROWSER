"""Single-threaded Playwright worker for authenticated, user-directed browser control."""
from __future__ import annotations

import ipaddress
import queue
import socket
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import ActionReceipt, ActionStatus, BrowserSnapshot


@dataclass
class _Job:
    name: str
    payload: dict
    future: Future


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
        self._jobs: queue.Queue[_Job | None] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="overmind-browser", daemon=True)
        self._ready = threading.Event()
        self._state = {"available": False, "running": False, "url": "", "title": "",
                       "error": "Browser engine has not started."}
        self._frame_lock = threading.Lock()
        self._latest_frame: bytes | None = None
        self._frame_sequence = 0
        self._frame_captured_at = 0.0
        self._stream_clients = 0
        self._thread.start()
        self._ready.wait(timeout=8)

    def _run(self) -> None:
        playwright = browser = page = None
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.route("**/*", self._route_guard)
            self._state.update(available=True, running=True, error="")
        except Exception as exc:
            self._state.update(available=False, running=False,
                               error=f"{type(exc).__name__}: {exc}")
        self._ready.set()
        while True:
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                with self._frame_lock:
                    streaming = self._stream_clients > 0
                if streaming and page is not None and self._state["available"]:
                    try:
                        frame = page.screenshot(type="jpeg", quality=58,
                                                animations="disabled", full_page=False)
                        with self._frame_lock:
                            self._latest_frame = frame
                            self._frame_sequence += 1
                            self._frame_captured_at = time.monotonic()
                    except Exception:
                        pass
                continue
            if job is None:
                break
            try:
                if job.name == "status":
                    result = dict(self._state)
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
                elif job.name in {"agent_navigate", "agent_click", "agent_type", "agent_scroll"}:
                    from .verification import executed_unverified, verify_navigation
                    from hashlib import sha256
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
                        else:
                            direction = job.payload.get("direction")
                            amount = job.payload.get("amount")
                            if direction not in {"up", "down"} or not isinstance(amount, int) or isinstance(amount, bool) or not 1 <= amount <= 1000:
                                raise ValueError("Invalid scroll direction or amount.")
                            page.mouse.wheel(0, amount if direction == "down" else -amount)
                            after = snapshot_now()
                            result = executed_unverified("scroll", before, after)
                        self._state.update(url=str(page.url), title=page.title(), error="")
                    except Exception as exc:
                        after = snapshot_now()
                        action_name = {
                            "agent_navigate": "navigate", "agent_click": "click",
                            "agent_type": "type_text", "agent_scroll": "scroll",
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
                    result = page.screenshot(type="jpeg", quality=60,
                                             animations="disabled", full_page=False)
                else:
                    raise ValueError("Unknown browser command.")
                job.future.set_result(result)
            except Exception as exc:
                self._state["error"] = f"{type(exc).__name__}: {exc}"
                job.future.set_exception(exc)
        try:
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

    def call(self, name: str, payload: dict | None = None, timeout: float = 25):
        if not self._thread.is_alive():
            raise RuntimeError("Browser worker is not running.")
        future: Future = Future()
        self._jobs.put(_Job(name, payload or {}, future))
        return future.result(timeout=timeout)

    def start_stream(self) -> None:
        with self._frame_lock:
            self._stream_clients += 1

    def stop_stream(self) -> None:
        with self._frame_lock:
            self._stream_clients = max(0, self._stream_clients - 1)

    def latest_frame(self) -> tuple[bytes | None, int, float]:
        """Return the newest cached JPEG without queuing work on the Playwright thread."""
        with self._frame_lock:
            return self._latest_frame, self._frame_sequence, self._frame_captured_at

    def stream_stats(self) -> dict[str, int | float]:
        with self._frame_lock:
            age_ms = (max(0.0, time.monotonic() - self._frame_captured_at) * 1000
                      if self._frame_captured_at else -1.0)
            return {"clients": self._stream_clients, "frames": self._frame_sequence,
                    "target_fps": 5, "last_frame_age_ms": round(age_ms, 1)}

    def close(self) -> None:
        self._jobs.put(None)
        self._thread.join(timeout=5)
