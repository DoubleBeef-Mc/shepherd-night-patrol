#!/usr/bin/env python3
"""Night-patrol dashboard server: static page + /api/state + manual patrol.
POST /api/patrol triggers one patrol round in a background thread.
Safety: concurrent runs are rejected, a cooldown prevents spam, and the
manual run never opens a GitHub issue. Set PATROL_TOKEN to require an
X-Patrol-Token header on the trigger endpoint."""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATE = ROOT / "data" / "state.json"
COOLDOWN_S = int(os.environ.get("PATROL_COOLDOWN_S", "300"))
_lock = threading.Lock()
_last_trigger = 0.0
_running = False


def _run_patrol():
    global _running
    try:
        import agent
        agent.run_once(no_issue=True)
    except Exception as e:  # keep dashboard alive on patrol failure
        print(f"manual patrol failed: {e}", flush=True)
    finally:
        _running = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            self._send(200, (WEB / "index.html").read_bytes(),
                       "text/html; charset=utf-8")
        elif self.path == "/api/demo":
            import agent
            self._send(200, agent.demo_state())
        elif self.path == "/api/state":
            body = STATE.read_bytes() if STATE.exists() else \
                b'{"stats":{},"candidates":[],"deadlines":[],"employees":[],"history":[],"alerts":[]}'
            self._send(200, body)
        elif self.path == "/api/patrol/status":
            self._send(200, {"running": _running,
                             "cooldown_s": COOLDOWN_S,
                             "seconds_since_trigger": round(time.time() - _last_trigger) if _last_trigger else None})
        elif self.path == "/healthz":
            self._send(200, b"ok", "text/plain")
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        global _last_trigger, _running
        if self.path != "/api/patrol":
            return self._send(404, {"error": "not found"})
        token = os.environ.get("PATROL_TOKEN", "")
        if token and self.headers.get("X-Patrol-Token") != token:
            return self._send(401, {"error": "unauthorized"})
        with _lock:
            now = time.time()
            if _running:
                return self._send(409, {"error": "patrol already running"})
            wait = COOLDOWN_S - (now - _last_trigger)
            if _last_trigger and wait > 0:
                return self._send(429, {"error": "cooldown", "retry_in_s": round(wait)})
            _last_trigger = now
            _running = True
        threading.Thread(target=_run_patrol, daemon=True).start()
        self._send(202, {"status": "patrol started", "opens_issue": False})


def serve(port=8080):
    print(f"Night Patrol dashboard http://0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    serve()
