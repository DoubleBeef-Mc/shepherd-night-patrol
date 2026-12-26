#!/usr/bin/env python3
"""Night-patrol dashboard server: static page + /api/state (reads data/state.json).
Run `python3 agent.py serve` on the Sprite; the public URL is the dashboard."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATE = ROOT / "data" / "state.json"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, (WEB / "index.html").read_bytes(),
                       "text/html; charset=utf-8")
        elif self.path == "/api/state":
            body = STATE.read_bytes() if STATE.exists() else b'{"stats":{},"candidates":[],"deadlines":[],"employees":[]}'
            self._send(200, body, "application/json; charset=utf-8")
        elif self.path == "/healthz":
            self._send(200, b"ok", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")


def serve(port=8080):
    print(f"Night Patrol dashboard http://0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    serve()
