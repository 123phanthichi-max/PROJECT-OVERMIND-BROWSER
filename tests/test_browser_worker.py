from overmind_browser.browser_worker import BrowserWorker, public_http_url


def test_browser_url_guard_rejects_local_and_private_addresses():
    assert public_http_url("http://127.0.0.1/")[0] is False
    assert public_http_url("http://10.0.0.4/")[0] is False
    assert public_http_url("http://localhost/")[0] is False
    assert public_http_url("file:///etc/passwd")[0] is False


def test_browser_url_guard_accepts_public_ip_literals():
    allowed, reason = public_http_url("https://8.8.8.8/")
    assert allowed is True
    assert "Public" in reason


def test_browser_worker_reports_action_queue_wait_metrics():
    import queue
    import threading

    worker = BrowserWorker.__new__(BrowserWorker)
    worker._stream_condition = threading.Condition()
    worker._stream_clients = 0
    worker._latest_frame_at = 0.0
    worker._frame_sequence = 0
    worker._stream_stats = {}
    worker._jobs = queue.Queue(maxsize=64)
    worker._queue_rejected = 0
    worker._queue_wait_total_ms = 0.0
    worker._queue_wait_samples = 0
    worker._queue_wait_max_ms = 0.0

    worker._record_queue_wait(12.5)
    worker._record_queue_wait(27.5)
    stats = worker.stream_stats()
    assert stats["action_queue_wait_ms"] == 20.0
    assert stats["action_queue_wait_max_ms"] == 27.5
    assert stats["action_queue_wait_samples"] == 2
