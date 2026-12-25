from overmind_browser.browser_worker import public_http_url


def test_browser_url_guard_rejects_local_and_private_addresses():
    assert public_http_url("http://127.0.0.1/")[0] is False
    assert public_http_url("http://10.0.0.4/")[0] is False
    assert public_http_url("http://localhost/")[0] is False
    assert public_http_url("file:///etc/passwd")[0] is False


def test_browser_url_guard_accepts_public_ip_literals():
    allowed, reason = public_http_url("https://8.8.8.8/")
    assert allowed is True
    assert "Public" in reason
