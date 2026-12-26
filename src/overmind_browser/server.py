"""Small authenticated dashboard/API for an InstaBox-hosted OVERMIND-BROWSER."""
from __future__ import annotations

import json
import os
import secrets
import time
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .agent_service import AgentService
from .browser_worker import BrowserWorker

PORT = int(os.environ.get("OVERMIND_PORT", "8765"))
PAIR_CODE = os.environ.get("OVERMIND_PAIR_CODE") or secrets.token_urlsafe(8)
SESSION_TOKEN = secrets.token_urlsafe(32)
PAIR_LOCK = __import__("threading").Lock()
PAIR_CODE_USED = False
BROWSER: BrowserWorker | None = None
AGENT: AgentService | None = None
PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#0e121e">
<title>OVERMIND Browser</title><style>
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#0e121e;color:#edf4ff}
*{box-sizing:border-box}body{margin:0;padding:20px;max-width:980px;margin:auto}
.brand{color:#69e0be;font-weight:800;letter-spacing:.15em;font-size:12px}
h1{font-size:30px;margin:12px 0 4px}.muted{color:#a6b3c9}
.card{background:#192031;border:1px solid #2b3852;border-radius:18px;padding:18px;margin:16px 0}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.pill{border-radius:30px;background:#153b35;color:#8df0d2;padding:7px 12px;font-size:12px}
button{border:0;border-radius:12px;background:#69e0be;color:#0e121e;padding:12px 16px;font-weight:800;cursor:pointer}
button.secondary{background:#35425c;color:#fff}button.danger{background:#a94c50;color:#fff}
input,textarea{width:100%;padding:12px;border-radius:10px;border:1px solid #35425c;background:#101827;color:#fff;margin:8px 0}
textarea{min-height:92px;resize:vertical}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101827;padding:12px;border-radius:10px;color:#c9d6eb}
.approval{border:1px solid #826c3c;border-radius:12px;padding:12px;margin:10px 0}
.tabbar{display:flex;gap:8px;margin:18px 0}.tabbar button{flex:1}.tabbar button.active{background:#8df0d2}.tabpanel{display:none}.tabpanel.active{display:block}.liveview{background:#080d16;border:1px solid #35425c;border-radius:14px;overflow:hidden;min-height:220px;display:grid;place-items:center}.liveview img{display:block;width:100%;height:auto;max-height:72vh;object-fit:contain}.live-meta{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0;color:#a6b3c9;font-size:13px}
.diag-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}.diag-metric{background:#101827;border:1px solid #2b3852;border-radius:12px;padding:12px}.diag-metric strong{display:block;font-size:22px;margin:6px 0}.diag-metric small{color:#a6b3c9}
</style></head><body><div class="brand">◈ OVERMIND / REMOTE BROWSER</div>
<div class="tabbar"><button id="controlTabButton" class="active" onclick="showTab('control')">Điều khiển</button><button id="liveTabButton" class="secondary" onclick="showTab('live')">◉ Live Browser</button><button id="performanceTabButton" class="secondary" onclick="showTab('performance')">Hiệu năng</button></div>
<main id="controlTab" class="tabpanel active"><h1>Browser Control</h1><div class="muted">Điều khiển browser từ Android, engine chạy trên InstaBox.</div>
<div class="card"><div class="row"><strong>Trạng thái máy chủ</strong><span class="pill" id="state">Đang kiểm tra…</span></div>
<p class="muted" id="detail">Đang lấy thông tin hệ thống.</p><button onclick="refresh()">Làm mới trạng thái</button></div>
<div class="card"><strong>Browser Engine</strong><p class="muted" id="engine">Đang kiểm tra engine…</p>
<div class="row"><input id="url" type="url" placeholder="https://example.com" style="flex:1;min-width:190px"><button onclick="navigate()">Mở trang</button></div>
<p class="muted" id="page">Chưa mở trang nào.</p>
<div class="row"><input id="selector" placeholder="CSS selector để click" style="flex:1;min-width:190px"><button onclick="clickElement()">Click phần tử</button></div>
<p class="muted">Click thủ công chỉ xác nhận lệnh đã chạy, không khẳng định mục tiêu đã đạt.</p>
<button onclick="shot()">Chụp màn hình</button><img id="preview" style="display:none;width:100%;margin-top:14px;border-radius:12px"></div>
<div class="card"><strong>AI Agent</strong><p class="muted">Giao nhiệm vụ bằng ngôn ngữ tự nhiên. Model API được cấu hình bằng biến môi trường trên máy chủ, không nhập API key vào trình duyệt.</p>
<textarea id="task" maxlength="4000" placeholder="Ví dụ: Mở example.com và kiểm tra tiêu đề trang."></textarea>
<div class="row"><button id="run" onclick="runTask()">Chạy nhiệm vụ</button><button class="secondary" onclick="controlTask('pause')">Tạm dừng</button><button class="secondary" onclick="controlTask('resume')">Tiếp tục</button><button class="danger" onclick="controlTask('cancel')">Hủy</button><button class="secondary" onclick="agentRefresh()">Cập nhật</button></div>
<p class="muted" id="agentState">Chưa có nhiệm vụ.</p><pre id="agentOutput">Agent đang chờ.</pre>
<div id="approvals"></div></div>
</main>
<main id="liveTab" class="tabpanel"><h1>◉ Live Browser</h1><p class="muted">Luồng ảnh JPEG liên tục từ Chromium. Mục tiêu ban đầu: 8 FPS; tốc độ thực tế phụ thuộc máy chủ và trang đang mở.</p><div class="row"><span class="pill" id="liveState">Đang chờ</span><button class="secondary" onclick="startLive()">Kết nối luồng</button><button class="secondary" onclick="stopLive()">Ngắt luồng</button></div><div class="liveview"><img id="liveFrame" alt="Live browser stream" style="display:none"><span id="livePlaceholder" class="muted">Mở tab này để xem trình duyệt đang hoạt động.</span></div><div class="live-meta"><span id="liveFps">Mục tiêu: 5 FPS</span><span id="livePage">Chưa có dữ liệu trang</span></div><p class="muted">Ảnh được gửi qua kết nối MJPEG đã xác thực. Khi ngắt luồng, máy chủ dừng chụp ảnh nền để tiết kiệm tài nguyên.</p></main>
<main id="performanceTab" class="tabpanel"><h1>Diagnostics · Hiệu năng</h1><p class="muted">Số liệu đo tại server. Tab này tách khỏi Live Browser, chỉ tự cập nhật khi đang mở và không gọi model.</p><div class="card"><div class="row"><span class="pill" id="perfMode">Đang tải</span><span class="muted" id="perfUpdated"></span></div><div class="live-meta"><span id="perfFrames">Frames: --</span><span id="perfClients">Clients: --</span><span id="perfAge">Ảnh cuối: --</span></div></div><div class="diag-grid"><div class="diag-metric"><span class="muted">Capture FPS</span><strong id="diagCaptureFps">—</strong><small id="diagCaptureMs">Capture — ms</small></div><div class="diag-metric"><span class="muted">Send FPS</span><strong id="diagSendFps">—</strong><small id="diagSendMs">Send — ms</small></div><div class="diag-metric"><span class="muted">JPEG / frame</span><strong id="diagFrameKb">—</strong><small id="diagFrameGap">Frame gap — ms</small><small id="diagFrameAge">Frame age — ms</small><small id="diagSkipped">Skipped —</small></div><div class="diag-metric"><span class="muted">Action queue</span><strong id="diagQueue">—</strong><small id="diagRejected">Rejected —</small><small id="diagQueueWait">Queue wait — ms</small></div><div class="diag-metric"><span class="muted">First action</span><strong id="diagFirstAction">—</strong><small>Task latency</small></div><div class="diag-metric"><span class="muted">Model latency</span><strong id="diagModelLatency">—</strong><small id="diagStreamingMode">Streaming —</small></div><div class="diag-metric"><span class="muted">Tokens in / out</span><strong id="diagTokens">—</strong><small>Latest task</small></div><div class="diag-metric"><span class="muted">Action execution</span><strong id="diagActionMs">—</strong><small>Accumulated ms</small></div></div><div class="card"><strong>Độ trễ & hoạt động tổng thể</strong><pre id="perfLatency">Chưa có dữ liệu.</pre><pre id="perfCounters">Chưa có dữ liệu.</pre></div></main>
<script>
let performanceTimer=null;
function showTab(name){const live=name==='live',perf=name==='performance';for(const key of ['control','live','performance']){document.getElementById(key+'Tab').classList.toggle('active',name===key);document.getElementById(key+'TabButton').classList.toggle('active',name===key)}if(live)startLive();else stopLive();if(perf){performanceRefresh();if(!performanceTimer)performanceTimer=setInterval(()=>{if(document.getElementById('performanceTab').classList.contains('active'))performanceRefresh()},3000)}else if(performanceTimer){clearInterval(performanceTimer);performanceTimer=null}}
function startLive(){const img=document.getElementById('liveFrame');if(img.dataset.running==='1')return;img.dataset.running='1';img.style.display='block';document.getElementById('livePlaceholder').style.display='none';document.getElementById('liveState').textContent='Đang kết nối…';img.onerror=()=>{document.getElementById('liveState').textContent='Mất luồng, đang thử lại…';img.dataset.running='0';setTimeout(()=>{if(document.getElementById('liveTab').classList.contains('active'))startLive()},1200)};img.onload=()=>{document.getElementById('liveState').textContent='Đang nhận ảnh live'};img.src='/api/stream.mjpg?ts='+Date.now()}
function stopLive(){const img=document.getElementById('liveFrame');if(img.dataset.running==='1'){img.dataset.running='0';img.removeAttribute('src')}document.getElementById('liveState').textContent='Đã ngắt luồng'}
async function api(path,options={}){let r=await fetch(path,{cache:'no-store',...options});let d=await r.json().catch(()=>({error:'Phản hồi máy chủ không hợp lệ.'}));if(!r.ok)throw new Error(d.error||('HTTP '+r.status));return d}
async function refresh(){try{let d=await api('/api/status');document.getElementById('state').textContent='PAIRED';document.getElementById('detail').textContent='Server online · '+(d.browser.available?'Browser ready':'Browser unavailable');document.getElementById('engine').textContent=d.browser.available?'Playwright Chromium sẵn sàng':'Engine chưa sẵn sàng: '+d.browser.error;document.getElementById('page').textContent=d.browser.url||'Chưa mở trang nào.'}catch(e){document.getElementById('state').textContent='OFFLINE';document.getElementById('detail').textContent=e.message}}
async function navigate(){try{let d=await api('/api/navigate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:document.getElementById('url').value})});document.getElementById('page').textContent=d.url||d.status||'Hoàn tất';refresh()}catch(e){document.getElementById('page').textContent=e.message}}
async function clickElement(){try{let d=await api('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({selector:document.getElementById('selector').value})});document.getElementById('page').textContent=d.url||d.status||'Hoàn tất';refresh()}catch(e){document.getElementById('page').textContent=e.message}}
async function shot(){try{let r=await fetch('/api/screenshot');if(!r.ok)throw Error('HTTP '+r.status);let img=document.getElementById('preview');img.src=URL.createObjectURL(await r.blob());img.style.display='block'}catch(e){document.getElementById('page').textContent=e.message}}
async function runTask(){let task=document.getElementById('task').value.trim();if(!task)return;let b=document.getElementById('run');b.disabled=true;try{let d=await api('/api/task',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task})});document.getElementById('agentState').textContent='Đã nhận nhiệm vụ · '+d.task_id;await agentRefresh()}catch(e){document.getElementById('agentState').textContent=e.message}finally{b.disabled=false}}
async function decide(id,approved){try{await api('/api/approvals/'+encodeURIComponent(id),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({approved})});await agentRefresh()}catch(e){document.getElementById('agentState').textContent=e.message}}
async function controlTask(action){try{await api('/api/task/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})});await agentRefresh()}catch(e){document.getElementById('agentState').textContent=e.message}}
async function agentRefresh(){try{let d=await api('/api/agent');document.getElementById('agentState').textContent='Trạng thái: '+d.status+(d.session_state?' · '+d.session_state:'');document.getElementById('agentOutput').textContent=JSON.stringify({task:d.task,final_message:d.final_message,reason:d.reason,steps:d.steps},null,2);let box=document.getElementById('approvals');box.replaceChildren();for(let a of (d.pending_approvals||[])){let card=document.createElement('div');card.className='approval';let p=document.createElement('p');p.textContent=a.description+' · '+JSON.stringify(a.arguments);card.appendChild(p);for(let [label,value,cls] of [['Cho phép',true,''],['Từ chối',false,'danger']]){let b=document.createElement('button');b.textContent=label;b.className=cls;b.onclick=()=>decide(a.approval_id,value);card.appendChild(b)}box.appendChild(card)}}catch(e){document.getElementById('agentState').textContent=e.message}}
async function performanceRefresh(){try{let d=await api('/api/performance'),p=d.agent||{},s=d.stream||{},t=d.task_telemetry||{},lat=p.latency_ms||{},set=(id,v)=>{let e=document.getElementById(id);if(e)e.textContent=v};set('perfMode',(p.counters?.sse_calls?'SSE đã dùng':'Chưa ghi nhận SSE')+(p.counters?.stream_fallback_calls?' · Có fallback':''));set('perfUpdated','Cập nhật: '+new Date((p.updated_at||Date.now()/1000)*1000).toLocaleTimeString());set('perfFrames','Frames: '+(s.frames??0)+' · mục tiêu '+(s.target_fps??8)+' FPS');set('perfClients','Clients: '+(s.clients??0));set('perfAge','Ảnh cuối: '+(s.last_frame_age_ms>=0?s.last_frame_age_ms+' ms':'chưa có'));set('diagCaptureFps',Number(s.fps||0).toFixed(1));set('diagCaptureMs','Capture '+Number(s.capture_ms||0).toFixed(1)+' ms');set('diagSendFps',Number(s.send_fps||0).toFixed(1));set('diagSendMs','Send '+Number(s.send_ms||0).toFixed(1)+' ms · max '+Number(s.send_max_ms||0).toFixed(1));set('diagFrameKb',(Number(s.frame_bytes||0)/1024).toFixed(1)+' KB');set('diagFrameGap','Gap '+Number(s.frame_gap_ms||0).toFixed(1)+' ms');set('diagFrameAge','Age '+Number(s.delivered_frame_age_ms||0).toFixed(1)+' ms · p95 '+Number(s.delivered_frame_age_p95_ms||0).toFixed(1)+' ms');set('diagSkipped','Skipped '+Number(s.skipped_frames||0)+' frames');set('diagQueue',Number(s.action_queue_depth||0)+' / '+Number(s.action_queue_capacity||64));set('diagRejected','Rejected '+Number(s.action_queue_rejected||0));set('diagQueueWait','Wait avg '+Number(s.action_queue_wait_ms||0).toFixed(1)+' ms · max '+Number(s.action_queue_wait_max_ms||0).toFixed(1)+' ms · n='+Number(s.action_queue_wait_samples||0));set('diagFirstAction',t.first_action_latency_ms==null?'—':Number(t.first_action_latency_ms).toFixed(0)+' ms');set('diagModelLatency',Number(t.model_latency_ms||0).toFixed(0)+' ms');set('diagStreamingMode',t.streaming_mode||'Streaming —');set('diagTokens',Number(t.input_tokens||0)+' / '+Number(t.output_tokens||0));set('diagActionMs',Number(t.action_execution_ms||0).toFixed(1)+' ms');set('perfLatency',JSON.stringify(lat,null,2));set('perfCounters',JSON.stringify({counters:p.counters||{},tokens:p.tokens||{},task:t,stream:s},null,2))}catch(e){document.getElementById('perfMode').textContent='Không lấy được số liệu';document.getElementById('perfCounters').textContent=e.message}}
refresh();agentRefresh();setInterval(agentRefresh,2500);
</script></body></html>"""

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
    def send_json(self, status: int, payload: dict) -> None:
        self.send_body(status, json.dumps(payload).encode(),
                       "application/json; charset=utf-8")

    def api_origin_ok(self) -> bool:
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        try:
            parsed = urlparse(origin)
            return parsed.scheme == "https" and bool(parsed.netloc) and parsed.netloc.lower() == host.lower()
        except ValueError:
            return False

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
        if "application/json" not in self.headers.get("Content-Type", ""):
            self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "JSON required."})
            return
        try:
            payload = json.loads(raw or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("JSON object required.")
            if parsed.path == "/api/task":
                task = payload.get("task")
                if not isinstance(task, str) or not task.strip() or len(task) > 4000:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Task must be 1-4000 characters."})
                    return
                if BROWSER is None or AGENT is None:
                    raise RuntimeError("Agent service is not initialized.")
                if not BROWSER.call("status", timeout=3).get("available"):
                    raise RuntimeError("Browser engine is unavailable.")
                result = AGENT.start(task.strip())
                self.send_json(HTTPStatus.ACCEPTED, result)
                return
            if parsed.path == "/api/task/control":
                action = payload.get("action")
                if not isinstance(action, str) or AGENT is None:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "A task control action is required."})
                    return
                self.send_json(HTTPStatus.OK, AGENT.control(action))
                return
            if parsed.path.startswith("/api/approvals/"):
                approval_id = parsed.path.rsplit("/", 1)[-1]
                approved = payload.get("approved")
                if not isinstance(approved, bool) or not approval_id:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "approved must be boolean."})
                    return
                if AGENT is None:
                    raise RuntimeError("Agent service is not initialized.")
                self.send_json(HTTPStatus.OK, AGENT.decide(approval_id, approved))
                return
            if parsed.path not in {"/api/navigate", "/api/click"}:
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API route."})
                return
            if BROWSER is None:
                raise RuntimeError("Browser worker is not initialized.")
            result = BROWSER.call(parsed.path.rsplit("/", 1)[-1], payload)
            self.send_json(HTTPStatus.OK, result)
        except KeyError as exc:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except PermissionError as exc:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except Exception as exc:
            self.send_json(HTTPStatus.BAD_GATEWAY, {"error": f"{type(exc).__name__}: {str(exc)[:300]}"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self.send_json(HTTPStatus.OK, {"status": "ok", "version": "0.3.0", "port": PORT})
            return
        if parsed.path == "/api/agent":
            if not self.authenticated():
                self.send_json(HTTPStatus.UNAUTHORIZED, {"authenticated": False})
                return
            self.send_json(HTTPStatus.OK, AGENT.status() if AGENT else {"status": "unavailable"})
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
            stream = BROWSER.stream_stats() if BROWSER else {"clients": 0, "frames": 0, "target_fps": 8, "last_frame_age_ms": -1}
            self.send_json(HTTPStatus.OK, {"authenticated": True, "browser": browser, "stream": stream})
            return
        if parsed.path == "/api/performance":
            if not self.authenticated():
                self.send_json(HTTPStatus.UNAUTHORIZED, {"authenticated": False})
                return
            agent_metrics = AGENT.performance_status() if AGENT else {}
            task_status = AGENT.status() if AGENT else {}
            task_telemetry = task_status.get("telemetry", {}) if isinstance(task_status, dict) else {}
            stream_metrics = BROWSER.stream_stats() if BROWSER else {
                "clients": 0, "frames": 0, "target_fps": 8, "last_frame_age_ms": -1
            }
            self.send_json(HTTPStatus.OK, {"agent": agent_metrics, "stream": stream_metrics,
                                           "task_telemetry": task_telemetry})
            return
        if parsed.path == "/api/stream.mjpg":
            if not self.authenticated():
                self.send_body(HTTPStatus.UNAUTHORIZED, b"Unauthorized.", "text/plain; charset=utf-8")
                return
            if BROWSER is None:
                self.send_body(HTTPStatus.SERVICE_UNAVAILABLE, b"Browser unavailable.", "text/plain; charset=utf-8")
                return
            BROWSER.subscribe_stream()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Connection", "close")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            last_sequence = 0
            try:
                while True:
                    item = BROWSER.wait_for_frame(last_sequence, timeout=2.0)
                    if item is None:
                        continue
                    sequence, frame, captured_at = item
                    part = (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " +
                            str(len(frame)).encode("ascii") + b"\r\n\r\n" + frame + b"\r\n")
                    started = time.perf_counter()
                    self.wfile.write(part)
                    self.wfile.flush()
                    skipped = max(0, sequence - last_sequence - 1)\n                    frame_age_ms = max(0.0, (time.monotonic() - captured_at) * 1000)\n                    BROWSER.record_stream_delivery(len(frame), time.perf_counter() - started,\n                                                   frame_age_ms=frame_age_ms, skipped_frames=skipped)\n                    last_sequence = sequence
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                BROWSER.unsubscribe_stream()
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
    global BROWSER, AGENT
    BROWSER = BrowserWorker()
    AGENT = AgentService(BROWSER)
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
