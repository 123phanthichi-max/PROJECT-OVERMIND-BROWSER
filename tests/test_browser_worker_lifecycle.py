from overmind_browser.browser_worker import BrowserWorker


def test_browser_worker_reports_status_even_when_engine_is_unavailable():
    worker = BrowserWorker()
    try:
        state = worker.call("status", timeout=5)
        assert "available" in state
        assert "error" in state
    finally:
        worker.close()
