from overmind_browser.models import BrowserSnapshot
from overmind_browser.reflex import FastDecision


def test_fast_decision_detects_changed_then_stable_page():
    observer = FastDecision()
    first = BrowserSnapshot("https://example.test", "Home", "fingerprint-1", page_text="Welcome")
    second = BrowserSnapshot("https://example.test", "Home", "fingerprint-1", page_text="Welcome")
    assert observer.inspect(first)["state"] == "changed"
    assert observer.inspect(second)["state"] == "stable"


def test_fast_decision_flags_common_error_and_loading_states():
    observer = FastDecision()
    error = BrowserSnapshot("https://example.test", "Access denied", "e1", page_text="403 forbidden")
    loading = BrowserSnapshot("https://example.test", "Please wait", "l1", page_text="Loading...")
    assert observer.inspect(error)["state"] == "error"
    assert observer.inspect(loading)["state"] == "loading"
