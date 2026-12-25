"""Small authenticated dashboard/API for an InstaBox-hosted OVERMIND-BROWSER."""
from __future__ import annotations
import json
import os
import secrets
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .browser_worker import BrowserWorker

PORT = int(os.environ.get("OVERMIND_PORT", "8765"))
PAIR_CODE = os.environ.get("OVERMIND_PAIR_CODE") or secrets.token_urlsafe(8)
SESSION_TOKEN = secrets.token_urlsafe(32)
PAIR_LOCK = __import__("threading").Lock()
PAIR_CODE_USED = False
BROWSER: BrowserWorker | None = None
PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0e121e"><title>OVERMIND Browser</title>
<style>
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#0e121e;color:#edf4ff}
*{box-sizing:border-box}body{margin:0;padding:24px;max-width:920px;margin:auto}
.brand{color:#69e0be;font-weight:800;letter-spacing:.15em;font-size:12px}
h1{font-size:32px;margin:12px 0 4px}.muted{color:#a6b3c9}
.card{background:#192031;border:1px solid #2b3852;border-radius:18px;padding:18px;margin:16px 0}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.pill{border-radius:30px;background:#153b35;color:#8df0d2;padding:7px 12px;font-size:12px}
button{border:0;border-radius:12px;background:#69e0be;color:#0e121e;padding:12px 16px;font-weight:800}
</style></head><body><div class="brand">◈ OVERMIND / REMOTE BROWSER</div>
<h1>Browser Control</h1><div class="muted">Bảng điều khiển máy chủ InstaBox</div>
<div class="card"><div class="row"><strong>Trạng thái máy chủ</strong>
<span class="pill" id="state">Đang kiểm tra…</span></div>
<p class="muted" id="detail">Đang lấy thông tin hệ thống.</p>
<button onclick="refresh()">Làm mới trạng thái</button></div>
<div class="card"><strong>Browser Engine</strong>
<p class="muted" id="engine">Đang kiểm tra engine…</p>
<div class="row"><input id="url" type="url" placeholder="https://example.com" style="flex:1;min-width:190px;padding:12px;border-radius:10px;border:1px solid #35425c;background:#101827;color:#fff">
<button onclick="navigate()">Mở trang</button></div>
<p class="muted" id="page">Chưa mở trang nào.</p>
<div class="row"><input id="selector" placeholder="CSS selector để click" style="flex:1;min-width:190px;padding:12px;border-radius:10px;border:1px solid #35425c;background:#101827;color:#fff"><button onclick="clickElement()">Click phần tử</button></div>
<p class="muted">Click chỉ báo đã thực thi, chưa khẳng định tác vụ trên trang đã thành công.</p>
<button onclick="shot()">Chụp màn hình</button>
<img id="preview" style="display:none;width:100%;margin-top:14px;border-radius:12px;border:1px solid #35425c">
</div>
<script>
async function refresh(){try{let r=await fetch('/api/status',{cache:'no-store'});let d=await r.json();
document.getElementById('state').textContent=d.authenticated?'PAIRED':'CHECK';
document.getElementById('detail').textContent='Server online · '+(d.browser.available?'Browser ready':'Browser unavailable');
document.getElementById('engine').textContent=d.browser.available?'Playwright Chromium sẵn sàng':'Engine chưa sẵn sàng: '+d.browser.error;
document.getElementById('page').textContent=d.browser.url||'Chưa mở trang nào.';
}catch(e){document.getElementById('state').textContent='OFFLINE';document.getElementById('detail').textContent='Không lấy được trạng thái API.'}}
async function navigate(){let url=document.getElementById('url').value;let r=await fetch('/api/navigate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});let d=await r.json();document.getElementById('page').textContent=d.url||d.error||d.status;refresh()}
async function clickElement(){let selector=document.getElementById('selector').value;let r=await fetch('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({selector})});let d=await r.json();document.getElementById('page').textContent=d.url||d.error||d.status;refresh()}
async function shot(){let r=await fetch('/api/screenshot');if(!r.ok){document.getElementById('page').textContent='Screenshot lỗi: '+r.status;return}let blob=await r.blob();let img=document.getElementById('preview');img.src=URL.createObjectURL(blob);img.style.display='block'}
refresh();</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    server_version = "OvermindBrowser/0.2"
    def log_message(self, fmt: str, *args: object) -> None:
        # Never log request query strings: /pair carries the pairing secret.
        print(f"[overmind] {self.command} {urlparse(self.path).path}", flush=True)
    def send_body(self, status: int, body: bytes, content_type: str,
                  headers: list[tuple[str, str]] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        for key, value in headers or []: self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)
    def authenticated(self) -> bool:
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        morsel = cookie.get("overmind_session")
        return bool(morsel and secrets.compare_digest(morsel.value, SESSION_TOKEN))
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/pair":
            self.send_body(HTTPStatus.NOT_FOUND, b"Not found.", "text/plain; charset=utf-8")
            return
        global PAIR_CODE_USED
        if int(self.headers.get("Content-Length", "0") or "0") > 1024:
            self.send_body(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"Request too large.",
                           "text/plain; charset=utf-8")
            return
        if "application/x-www-form-urlencoded" not in self.headers.get("Content-Type", ""):
            self.send_body(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, b"Expected form encoding.",
                           "text/plain; charset=utf-8")
            return
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0") or "0"))
        from urllib.parse import parse_qs
        code = parse_qs(raw.decode("utf-8", errors="replace")).get("code", [""])[0]
        with PAIR_LOCK:
            valid = (not PAIR_CODE_USED) and secrets.compare_digest(code, PAIR_CODE)
            if valid:
                PAIR_CODE_USED = True
        if not valid:
            self.send_body(HTTPStatus.UNAUTHORIZED, b"Invalid or already-used pairing code.",
                           "text/plain; charset=utf-8")
            return
        cookie = f"overmind_session={SESSION_TOKEN}; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=86400"
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def send_json(self, status: int, payload: dict) -> None:
        self.send_body(status, json.dumps(payload).encode(),
                       "application/json; charset=utf-8")

    def api_origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return bool(origin) and urlparse(origin).netloc == self.headers.get("Host")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        size = int(self.headers.get("Content-Length", "0") or "0")
        if size > 32768:
            self.send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request too large."})
            return
        raw = self.rfile.read(size)
        if parsed.path == "/pair":
            global PAIR_CODE_USED
            if "application/x-www-form-urlencoded" not in self.headers.get("Content-Type", ""):
                self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Form encoding required."})
                return
            from urllib.parse import parse_qs
            code = parse_qs(raw.decode("utf-8", errors="replace")).get("code", [""])[0]
            with PAIR_LOCK:
                valid = (not PAIR_CODE_USED) and secrets.compare_digest(code, PAIR_CODE)
                if valid:
                    PAIR_CODE_USED = True
            if not valid:
                self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid or already-used pairing code."})
                return
            cookie = f"overmind_session={SESSION_TOKEN}; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=86400"
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", cookie)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if not self.authenticated():
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Pair this device first."})
            return
        if not self.api_origin_ok():
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "Cross-origin request blocked."})
            return
        if parsed.path not in {"/api/navigate", "/api/click"}:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API route."})
            return
        if "application/json" not in self.headers.get("Content-Type", ""):
            self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "JSON required."})
            return
        try:
            payload = json.loads(raw or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("JSON object required.")
            if BROWSER is None:
                raise RuntimeError("Browser worker is not initialized.")
            result = BROWSER.call(parsed.path.rsplit("/", 1)[-1], payload)
            self.send_json(HTTPStatus.OK, result)
        except PermissionError as exc:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except Exception as exc:
            self.send_json(HTTPStatus.BAD_GATEWAY, {"error": f"{type(exc).__name__}: {exc}"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self.send_json(HTTPStatus.OK, {"status": "ok", "version": "0.3.0", "port": PORT})
            return
        if parsed.path == "/api/status":
            if not self.authenticated():
                self.send_json(HTTPStatus.UNAUTHORIZED, {"authenticated": False})
                return
            try:
                browser = BROWSER.call("status", timeout=3) if BROWSER else {
                    "available": False, "error": "Browser worker not initialized.", "url": ""}
            except Exception as exc:
                browser = {"available": False, "error": str(exc), "url": ""}
            self.send_json(HTTPStatus.OK, {"authenticated": True, "browser": browser})
            return
        if parsed.path == "/api/screenshot":
            if not self.authenticated():
                self.send_body(HTTPStatus.UNAUTHORIZED, b"Unauthorized.", "text/plain; charset=utf-8")
                return
            try:
                if BROWSER is None:
                    raise RuntimeError("Browser worker is not initialized.")
                png = BROWSER.call("screenshot")
                self.send_body(HTTPStatus.OK, png, "image/png")
            except Exception as exc:
                self.send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
            return
        if parsed.path == "/pair":
            self.send_body(HTTPStatus.METHOD_NOT_ALLOWED, b"Use POST for pairing.",
                           "text/plain; charset=utf-8")
            return
        if parsed.path == "/" and self.authenticated():
            self.send_body(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
            return
        if parsed.path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT); self.end_headers(); return
        self.send_body(HTTPStatus.UNAUTHORIZED, b"Pair this device at /pair first.",
                       "text/plain; charset=utf-8")

def main() -> None:
    print("OVERMIND-BROWSER server starting", flush=True)
    print(f"Pairing code (enter only in your OVERMIND app): {PAIR_CODE}", flush=True)
    global BROWSER
    BROWSER = BrowserWorker()
    state = BROWSER.call("status", timeout=3)
    print(f"Browser engine available: {state.get('available', False)}", flush=True)
    if state.get("error"):
        print(f"Browser engine note: {state['error']}", flush=True)
    print(f"Listening on 0.0.0.0:{PORT}", flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    finally:
        BROWSER.close()

if __name__ == "__main__":
    main()
