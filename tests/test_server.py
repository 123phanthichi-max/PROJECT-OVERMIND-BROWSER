from __future__ import annotations

import http.client
import json
import threading

from http.server import ThreadingHTTPServer

import overmind_browser.server as app


def run_server(monkeypatch):
    monkeypatch.setattr(app, "PAIR_CODE", "pair-code-test")
    monkeypatch.setattr(app, "SESSION_TOKEN", "session-token-test")
    monkeypatch.setattr(app, "PAIR_CODE_USED", False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_health_endpoint_is_public_and_contains_no_secret(monkeypatch):
    server, thread = run_server(monkeypatch)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port)
        conn.request("GET", "/health")
        response = conn.getresponse()
        payload = json.loads(response.read())
        assert response.status == 200
        assert payload["status"] == "ok"
        assert "pair-code-test" not in json.dumps(payload)
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_pairing_sets_session_cookie_and_unlocks_dashboard(monkeypatch):
    server, thread = run_server(monkeypatch)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port)
        conn.request("GET", "/pair?code=pair-code-test")
        legacy = conn.getresponse()
        legacy.read()
        assert legacy.status == 405

        conn.request("POST", "/pair", body="code=wrong-code",
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        denied = conn.getresponse()
        denied.read()
        assert denied.status == 401

        conn.request("POST", "/pair", body="code=pair-code-test",
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        paired = conn.getresponse()
        paired.read()
        assert paired.status == 303
        cookie = paired.getheader("Set-Cookie")
        assert cookie is not None
        assert "HttpOnly" in cookie
        assert "Secure" in cookie

        conn.request("POST", "/pair", body="code=pair-code-test",
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        reused = conn.getresponse()
        reused.read()
        assert reused.status == 401

        conn.request("GET", "/", headers={"Cookie": cookie.split(";", 1)[0]})
        dashboard = conn.getresponse()
        body = dashboard.read().decode()
        assert dashboard.status == 200
        assert "Browser Control" in body
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_rejects_missing_session(monkeypatch):
    server, thread = run_server(monkeypatch)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port)
        conn.request("GET", "/")
        response = conn.getresponse()
        response.read()
        assert response.status == 401
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

def test_api_status_requires_pairing(monkeypatch):
    server, thread = run_server(monkeypatch)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port)
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        response.read()
        assert response.status == 401
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
