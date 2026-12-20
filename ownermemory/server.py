"""The review app: a small local web server and one page.

    GET  /                          the page (ownermemory/web/index.html)
    GET  /api/firm                  the practice and its clients, with counts
    GET  /api/clients/<id>          one client: owner's files, Claude's memory, this month's flags
    POST /api/clients/<id>/note     {"text": "..."}  re-read the client with an extra note from
                                    the owner (calls the API unless that exact note was read before)

Standard library only. Reviews (looks right / wrong) live in the browser, not here.
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import pipeline, reader

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
CLIENT_RE = re.compile(r"^/api/clients/([a-z0-9-]+)(/note)?$")


class Handler(BaseHTTPRequestHandler):
    offline = False

    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _ids(self) -> set[str]:
        return {c["id"] for c in reader.firm()["clients"]}

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/firm":
            return self._json(pipeline.firm_summary(offline=True))
        m = CLIENT_RE.match(path)
        if m and not m.group(2) and m.group(1) in self._ids():
            return self._json(pipeline.client_view(m.group(1), offline=True))
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        m = CLIENT_RE.match(self.path)
        if not (m and m.group(2) and m.group(1) in self._ids()):
            return self._json({"error": "not found"}, 404)
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 20000)
            text = str(json.loads(self.rfile.read(length) or b"{}").get("text", ""))[:4000]
        except (ValueError, json.JSONDecodeError):
            return self._json({"error": "send JSON like {\"text\": \"...\"}"}, 400)
        if not text.strip():
            return self._json({"error": "the note is empty"}, 400)
        view = pipeline.client_view(m.group(1), offline=self.offline, note=text)
        self._json(view, 200 if not view["error"] else 503)


def serve(port: int = 8767, offline: bool = False) -> None:
    Handler.offline = offline
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"owner memory review app: http://127.0.0.1:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
