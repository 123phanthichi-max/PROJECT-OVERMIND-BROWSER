from __future__ import annotations

import threading
from collections import deque

from overmind_browser.browser_worker import BrowserWorker


def make_worker() -> BrowserWorker:
    worker = BrowserWorker.__new__(BrowserWorker)
    worker._stream_condition = threading.Condition()
    worker._stream_clients = 0
    worker._latest_frame = b""
    worker._latest_frame_at = 0.0
    worker._frame_sequence = 0
    worker._stream_frame_times = deque(maxlen=60)
    worker._stream_send_times = deque(maxlen=60)
    worker._stream_frame_age_samples = deque(maxlen=120)
    worker._stream_skipped_frames = 0
    worker._stream_stats = {
        "fps": 0.0, "frames": 0, "capture_errors": 0,
        "capture_ms": 0.0, "frame_gap_ms": 0.0, "frame_bytes": 0,
        "send_fps": 0.0, "send_ms": 0.0, "send_max_ms": 0.0,
        "send_frames": 0, "send_bytes_total": 0,
    }
    return worker


def test_stream_metrics_report_eight_fps_and_frame_cost() -> None:
    worker = make_worker()
    worker._publish_frame(b"jpeg-one", 1.0, 0.020)
    worker._publish_frame(b"jpeg-two", 1.125, 0.030)
    stats = worker.stream_stats()
    assert stats["fps"] == 8.0
    assert stats["frames"] == 2
    assert stats["capture_ms"] == 30.0
    assert stats["frame_gap_ms"] == 125.0
    assert stats["frame_bytes"] == len(b"jpeg-two")
    assert stats["sequence"] == 2


def test_stream_subscriber_receives_latest_frame_and_disconnect_clears_it() -> None:
    worker = make_worker()
    worker.subscribe_stream()
    worker._publish_frame(b"jpeg", 10.0, 0.01)
    item = worker.wait_for_frame(0, timeout=0.01)
    assert item is not None
    assert item[:2] == (1, b"jpeg")
    assert item[2] == 10.0
    worker.unsubscribe_stream()
    assert worker.stream_stats()["clients"] == 0
    assert worker.wait_for_frame(0, timeout=0.01) is None


def test_stream_delivery_metrics_track_write_flush_cost_and_volume() -> None:
    worker = make_worker()
    worker.record_stream_delivery(1200, 0.025)
    stats = worker.stream_stats()
    assert stats["send_ms"] == 25.0
    assert stats["send_max_ms"] == 25.0
    assert stats["send_frames"] == 1
    assert stats["send_bytes_total"] == 1200


def test_stream_handler_writes_frames_without_time_shadowing() -> None:
    from overmind_browser import server

    class FakeBrowser:
        def __init__(self):
            self.unsubscribed = False
            self.sent = []
        def subscribe_stream(self): pass
        def wait_for_frame(self, sequence, timeout):
            if sequence >= 2:
                raise BrokenPipeError()
            return sequence + 1, b"jpeg-frame", 123.0
        def record_stream_delivery(self, size, elapsed, **kwargs):
            self.sent.append((size, kwargs))
        def unsubscribe_stream(self):
            self.unsubscribed = True

    class FakeWriter:
        def __init__(self): self.payloads = []
        def write(self, payload): self.payloads.append(payload)
        def flush(self): pass

    class FakeRequest:
        path = "/api/stream.mjpg"
        wfile = FakeWriter()
        def authenticated(self): return True
        def send_response(self, status): self.status = status
        def send_header(self, key, value): pass
        def end_headers(self): pass

    previous = server.BROWSER
    browser = FakeBrowser()
    request = FakeRequest()
    try:
        server.BROWSER = browser
        server.Handler.do_GET(request)
    finally:
        server.BROWSER = previous
    assert request.status == 200
    assert len(request.wfile.payloads) == 2
    assert all(b"image/jpeg" in part and b"jpeg-frame" in part for part in request.wfile.payloads)
    assert browser.sent[0][1]["frame_age_ms"] >= 0
    assert browser.unsubscribed


def test_cdp_capture_uses_fast_jpeg_and_decodes_bytes() -> None:
    import base64

    from overmind_browser.browser_worker import _capture_jpeg

    class FakeCDP:
        def __init__(self):
            self.method = None
            self.params = None
        def send(self, method, params):
            self.method = method
            self.params = params
            return {"data": base64.b64encode(b"jpeg-data").decode("ascii")}

    cdp = FakeCDP()
    assert _capture_jpeg(cdp, quality=60) == b"jpeg-data"
    assert cdp.method == "Page.captureScreenshot"
    assert cdp.params["format"] == "jpeg"
    assert cdp.params["quality"] == 60
    assert cdp.params["optimizeForSpeed"] is True
    assert cdp.params["captureBeyondViewport"] is False


def test_stream_delivery_tracks_frame_age_and_skipped_frames() -> None:
    worker = make_worker()
    worker.record_stream_delivery(1000, 0.01, frame_age_ms=42.5, skipped_frames=3)
    worker.record_stream_delivery(900, 0.02, frame_age_ms=60.0, skipped_frames=2)
    stats = worker.stream_stats()
    assert stats["delivered_frame_age_ms"] == 60.0
    assert stats["delivered_frame_age_p95_ms"] == 42.5 or stats["delivered_frame_age_p95_ms"] == 60.0
    assert stats["skipped_frames"] == 5

def test_fresh_frame_returns_only_recent_latest_capture() -> None:
    import time

    worker = make_worker()
    worker._publish_frame(b"newest-jpeg", time.monotonic(), 0.01)
    assert worker.fresh_frame(max_age_ms=100) == b"newest-jpeg"

    worker._latest_frame_at = time.monotonic() - 1.0
    assert worker.fresh_frame(max_age_ms=100) is None
