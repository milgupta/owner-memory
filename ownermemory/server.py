"""The review app: a small local web server and one page.

    GET  /                          the page (ownermemory/web/index.html)
    GET  /api/firm                  the practice and its clients, with counts
    GET  /api/clients/<id>          one client: owner's files, Claude's memory, this month's flags
    POST /api/clients/<id>/note     {"text": "..."}  re-read the client with an extra note from
                                    the owner (calls the API unless that exact note was read before)

    The handover agent:
    GET  /api/agent/samples         the sample packets, and which have a recorded run
    GET  /api/agent/replay/<id>     a recorded run (agent_runs/<id>.json)
    POST /api/agent/run             body: a PDF (Content-Type application/pdf), or JSON {"sample": id}.
                                    Starts the agent in the background; returns {"run_id"}
    GET  /api/agent/run/<run>?after=N   events after the Nth, and the result once it is done
    GET  /packets/<id>-handover-packet.pdf

Standard library only. Reviews (looks right / wrong) live in the browser, not here.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import agent, packet, pipeline, reader

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
CLIENT_RE = re.compile(r"^/api/clients/([a-z0-9-]+)(/note)?$")
MAX_PDF = 32 * 1024 * 1024
RUNS: dict[str, dict] = {}  # live agent runs, in memory only


def samples() -> list[dict]:
    return [{"id": c["id"], "name": c["name"], "business": c["business"],
             "pdf": f"packets/{c['id']}-handover-packet.pdf",
             "recorded": (agent.RUNS_DIR / f"{c['id']}.json").exists()} for c in reader.firm()["clients"]]


def start_run(pdf: bytes) -> str:
    rid = uuid.uuid4().hex[:12]
    state = {"events": [], "done": False, "result": None}
    RUNS[rid] = state

    def work() -> None:
        try:
            res = agent.run(pdf, state["events"].append)
            state["result"] = {k: res[k] for k in ("finished", "seconds", "usage", "cost_usd", "state")}
        except Exception as exc:  # shown on the page; the server keeps running
            state["events"].append({"t": 0, "type": "error", "text": f"The agent stopped: {exc}"})
        state["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return rid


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
        if path == "/api/agent/samples":
            return self._json(samples())
        m = re.match(r"^/api/agent/replay/([a-z0-9-]+)$", path)
        if m and m.group(1) in self._ids() and (agent.RUNS_DIR / f"{m.group(1)}.json").exists():
            return self._send(200, (agent.RUNS_DIR / f"{m.group(1)}.json").read_bytes(), "application/json")
        m = re.match(r"^/api/agent/run/([a-f0-9]{12})$", path)
        if m and m.group(1) in RUNS:
            st = RUNS[m.group(1)]
            after = int(re.search(r"after=(\d+)", self.path).group(1)) if "after=" in self.path else 0
            return self._json({"events": st["events"][after:], "done": st["done"],
                               "result": st["result"] if st["done"] else None})
        m = re.match(r"^/packets/([a-z0-9-]+)-handover-packet\.pdf$", path)
        if m and m.group(1) in self._ids():
            f = packet.PACKET_DIR / f"{m.group(1)}-handover-packet.pdf"
            if not f.exists():
                packet.make_packet(m.group(1))
            return self._send(200, f.read_bytes(), "application/pdf")
        m = CLIENT_RE.match(path)
        if m and not m.group(2) and m.group(1) in self._ids():
            return self._json(pipeline.client_view(m.group(1), offline=True))
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/api/agent/run":
            return self._agent_run()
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


    def _agent_run(self) -> None:
        if self.offline:
            return self._json({"error": "the server was started with --offline, so the agent cannot run"}, 503)
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0 or length > MAX_PDF:
            return self._json({"error": "send a PDF up to 32 MB"}, 400)
        body = self.rfile.read(length)
        if self.headers.get("Content-Type", "").startswith("application/json"):
            try:
                cid = str(json.loads(body).get("sample", ""))
            except json.JSONDecodeError:
                cid = ""
            if cid not in self._ids():
                return self._json({"error": "unknown sample"}, 400)
            body = packet.make_packet(cid).read_bytes()
        elif not body.startswith(b"%PDF"):
            return self._json({"error": "that file is not a PDF"}, 400)
        self._json({"run_id": start_run(body)})


def serve(port: int = 8767, offline: bool = False) -> None:
    Handler.offline = offline
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"owner memory review app: http://127.0.0.1:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
