"""A local stand-in for the deployed API, so the venue editor works on your machine (Python + OR-Tools).

    .venv/bin/python scripts/dev_api.py          # http://127.0.0.1:8797, proxied by Vite at /api

POST /api/layout  body: an instance with venue + layout settings  ->  {status, message, venue, events, check}
POST /api/solve   body: an instance with placed tables            ->  {status, plan, events}

Listens on localhost only. Same code paths as the CLI (shaadi.layout, shaadi.portfolio); nothing is stored.
"""
from __future__ import annotations

import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pydantic import ValidationError

from shaadi.canonical import instance_hash
from shaadi.events import EventLog
from shaadi.layout import layout_report
from shaadi.model import Instance
from shaadi.portfolio import run_portfolio

PORT = 8797
MAX_BODY = 5 * 1024 * 1024


def layout(inst: Instance) -> dict:
    return layout_report(inst, run_id=f"layout-{instance_hash(inst)[:12]}")[1]


def solve(inst: Instance) -> dict:
    log = EventLog(run_id=f"solve-{instance_hash(inst)[:12]}")
    res = run_portfolio(inst, seeds=[1], log=log)
    best = res.best
    return {"status": best.status, "plan": {"assignment": best.assignment, "objective": best.objective},
            "events": [e.model_dump() for e in log.events]}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        route = {"/api/layout": layout, "/api/solve": solve}.get(self.path)
        if route is None:
            return self._send(404, {"error": "unknown route"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._send(413, {"error": "body missing or too large"})
        try:
            inst = Instance.model_validate_json(self.rfile.read(n))
        except ValidationError as e:
            return self._send(400, {"error": "invalid instance", "details": json.loads(e.json())[:10]})
        try:
            return self._send(200, route(inst))
        except Exception as e:                     # a local dev tool: show the error rather than hide it
            traceback.print_exc()
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"dev_api {self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")


if __name__ == "__main__":
    print(f"dev API on http://127.0.0.1:{PORT} (Ctrl-C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
