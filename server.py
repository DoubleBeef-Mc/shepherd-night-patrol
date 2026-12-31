#!/usr/bin/env python3
"""Shepherd Night Patrol HTTP server (stdlib)."""

from __future__ import annotations

import http.server
import json
import os
import socketserver
from typing import Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, 'web')
BRIEF_FILE = os.path.join(BASE_DIR, 'brief.json')


class PatrolHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def do_GET(self) -> None:
        if self.path == '/api/brief':
            self._send_json(self._read_brief())
            return
        if self.path == '/api/patrol':
            self._send_json({'status': 'ok', 'message': 'use agent.py --run-once'})
            return
        super().do_GET()

    def _read_brief(self) -> dict[str, Any]:
        if os.path.exists(BRIEF_FILE):
            with open(BRIEF_FILE, 'r', encoding='utf-8') as fh:
                return json.load(fh)
        return {'status': 'no brief yet', 'generated_at': None}

    def _send_json(self, data: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_server(port: int = 8080) -> None:
    with socketserver.TCPServer(('0.0.0.0', port), PatrolHandler) as httpd:
        print(f'Shepherd dashboard on http://0.0.0.0:{port}')
        httpd.serve_forever()


if __name__ == '__main__':
    run_server()
