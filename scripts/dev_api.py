"""A local stand-in for the deployed API, so the whole flow works on your machine (Python + OR-Tools).

    .venv/bin/python scripts/dev_api.py          # http://127.0.0.1:8797, proxied by Vite at /api

Stateless: the browser owns the wedding and sends it with every call. All routes are POST with a JSON body.

  /api/layout        instance                               -> {status, message, venue, events, check, ...}
  /api/solve         instance                               -> {status, plan, events}
  /api/solve/stream  instance                               -> text/event-stream: one `data:` line per solver event
                                                               as it happens, then `event: done` with {status, plan}
  /api/change/stream {instance, assignment, actions, trigger?}
                                                         -> the same stream for a wedding-day change: the actions
                                                            applied, then a re-seat anchored on `assignment` (fewest
                                                            moves); `done` adds {instance, diff}
  /api/why           {instance, assignment, guest, not}     -> {why_not}  ("why isn't this guest at that table?")
  /api/seats         {instance, assignment}                 -> {tables}  (each guest's chair at their table)
  /api/import        {filename, data_b64}                   -> {guests, actions, issues, questions, unparsed_notes}
  /api/generate      {guests, seed}                         -> {guests, relations, settings}  (seeded, synthetic)
  /api/apply         {instance, actions}                    -> {instance, issues}
  /api/notes/parse   {instance, items: [{guest, note?}]}    -> {extractor, results}
  /api/notes/confirm {instance, guest, note?, accept: [id]} -> {actions}

Notes are read by the rule-based extractor (offline, free). Set SHAADI_NL_CLI=1 to read them with Claude through the
`claude` CLI instead: that uses the developer's Claude subscription, so it's off by default.

Listens on localhost only. Same code paths as the deployed API; nothing is stored.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pydantic import ValidationError

from shaadi.actions import ActionList, apply_actions
from shaadi.canonical import instance_hash
from shaadi.events import EventLog
from shaadi.explain import why_not
from shaadi.generator import GenConfig, generate
from shaadi.layout import layout_report
from shaadi.model import Instance, Plan
from shaadi.nl import Cached, MemoryCache, RuleExtractor, parse_note
from shaadi.nl import confirm as confirm_note
from shaadi.portfolio import run_portfolio
from shaadi.resolve import NameIndex
from shaadi.seats import seat_plan
from shaadi.plans import diff
from shaadi.sheet import import_sheet

PORT = int(os.environ.get("SHAADI_DEV_API_PORT", "8797"))
MAX_BODY = 8 * 1024 * 1024
MAX_GUESTS, MAX_NOTES, MAX_NOTE_CHARS = 1500, 10, 2000


class BadRequest(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _instance(body: dict, key: str | None = "instance") -> Instance:
    try:
        return Instance.model_validate(body[key] if key else body)
    except (KeyError, ValidationError) as e:
        raise BadRequest(400, f"invalid instance: {str(e)[:300]}") from e


# --- solving -----------------------------------------------------------------------------------------------------------
def layout(body: dict) -> dict:
    inst = _instance(body, None)
    return layout_report(inst, run_id=f"layout-{instance_hash(inst)[:12]}")[1]


def _solve(inst: Instance, sinks=(), anchor: Plan | None = None) -> dict:
    log = EventLog(run_id=f"solve-{instance_hash(inst)[:12]}", sinks=sinks)
    best = run_portfolio(inst, seeds=[1], log=log, anchor=anchor).best
    return {"status": best.status, "plan": {"assignment": best.assignment, "objective": best.objective},
            "events": [e.model_dump() for e in log.events]}


def _change(body: dict):
    """A wedding-day change: apply the actions, then a re-seat anchored on the plan the planner has."""
    old = _instance(body)
    assignment = body.get("assignment")
    if not isinstance(assignment, dict) or not assignment:
        raise BadRequest(400, "send the current plan as assignment: {guest id: table id}")
    try:
        acts = ActionList.model_validate({"actions": body.get("actions") or []}).actions
    except ValidationError as e:
        raise BadRequest(400, f"invalid actions: {str(e)[:300]}") from e
    new, issues = apply_actions(old, acts)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise BadRequest(422, "; ".join(i.message for i in errors)[:300])
    anchor = Plan(assignment=assignment)

    def work(sinks) -> dict:
        out = _solve(new, sinks, anchor=anchor)
        d = diff(old, anchor, new, Plan(assignment=out["plan"]["assignment"]))
        return {**out, "instance": new.model_dump(mode="json"), "diff": d.model_dump(mode="json")}
    return work


def solve(body: dict) -> dict:
    return _solve(_instance(body, None))


def why(body: dict) -> dict:
    inst = _instance(body)
    assignment = body.get("assignment") or {}
    guest, target = str(body.get("guest", "")), str(body.get("not", ""))
    if guest not in assignment:
        raise BadRequest(404, f"{guest} isn't seated in this plan")
    if target not in {z.id for z in inst.venue.zones}:
        raise BadRequest(404, f"no table {target}")
    return {"why_not": why_not(inst, Plan(assignment=assignment), guest, target).model_dump(mode="json")}


def seats(body: dict) -> dict:
    inst = _instance(body)
    assignment = body.get("assignment") or {}
    if not isinstance(assignment, dict):
        raise BadRequest(400, "assignment: an object of guest id -> table id")
    known = {z.id for z in inst.venue.zones}
    return seat_plan(inst, {g: z for g, z in assignment.items() if z in known}).model_dump(mode="json")


# --- guests ------------------------------------------------------------------------------------------------------------
def import_file(body: dict) -> dict:
    try:
        data = base64.b64decode(str(body["data_b64"]), validate=True)
    except Exception as e:
        raise BadRequest(400, "send the file as base64 in data_b64") from e
    if len(data) > 5_000_000:
        raise BadRequest(413, "sheet too large (5 MB max)")
    res = import_sheet(data, str(body.get("filename") or "guests.csv"))
    if len(res.guests) > MAX_GUESTS:
        raise BadRequest(422, f"at most {MAX_GUESTS} guests per wedding")
    return {"guests": [g.model_dump(mode="json") for g in res.guests],
            "actions": [json.loads(a.model_dump_json()) for a in res.actions],
            "questions": [q.model_dump(mode="json") for q in res.questions],
            "issues": [i.model_dump(mode="json") for i in res.issues], "unparsed_notes": res.unparsed_notes}


def gen(body: dict) -> dict:
    n, seed = int(body.get("guests", 120)), int(body.get("seed", 1))
    if not 10 <= n <= MAX_GUESTS:
        raise BadRequest(422, f"between 10 and {MAX_GUESTS} guests")
    inst = generate(seed, GenConfig(guests=n))
    return {"guests": [g.model_dump(mode="json") for g in inst.guests],
            "relations": [r.model_dump(mode="json") for r in inst.relations],
            "settings": inst.settings.model_dump(mode="json")}


def apply(body: dict) -> dict:
    inst = _instance(body)
    try:
        acts = ActionList.model_validate({"actions": body.get("actions") or []}).actions
    except ValidationError as e:
        raise BadRequest(400, f"invalid actions: {str(e)[:300]}") from e
    out, issues = apply_actions(inst, acts)
    return {"instance": out.model_dump(mode="json"), "issues": [i.model_dump(mode="json") for i in issues]}


# --- notes -------------------------------------------------------------------------------------------------------------
_cache = MemoryCache()        # the CLI's answers, so confirm re-reads the note exactly as parse did


def _extractor():
    if os.environ.get("SHAADI_NL_CLI") == "1":
        from shaadi.nl.claude_cli import ClaudeCliExtractor
        from shaadi.nl.llm import PRIMARY_MODEL
        return "claude-cli", Cached(ClaudeCliExtractor(PRIMARY_MODEL), _cache, model=f"cli:{PRIMARY_MODEL}")
    return "rules", RuleExtractor()


def _items(raw, inst: Instance) -> list[tuple[str, str]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_NOTES:
        raise BadRequest(400, f"send 1 to {MAX_NOTES} items")
    gmap = {g.id: g for g in inst.guests}
    out = []
    for it in raw:
        gid = str(it.get("guest", ""))
        if gid not in gmap:
            raise BadRequest(404, f"no guest {gid}")
        note = gmap[gid].notes if it.get("note") is None else str(it["note"])
        if len(note) > MAX_NOTE_CHARS:
            raise BadRequest(413, f"notes are limited to {MAX_NOTE_CHARS} characters")
        out.append((gid, note))
    return out


def _parse(inst: Instance, items: list[tuple[str, str]]):
    name, ex = _extractor()
    index = NameIndex(inst.guests)
    return name, [parse_note(note, gid, inst.guests, ex, index=index) for gid, note in items]


def notes_parse(body: dict) -> dict:
    inst = _instance(body)
    name, res = _parse(inst, _items(body.get("items"), inst))
    return {"extractor": name, "results": [r.to_json() for r in res]}


def notes_confirm(body: dict) -> dict:
    inst = _instance(body)
    _, [res] = _parse(inst, _items([{"guest": body.get("guest"), "note": body.get("note")}], inst))
    try:
        acts = confirm_note(res, [str(x) for x in body.get("accept") or []], by="local")
    except KeyError as e:
        raise BadRequest(409, f"{e.args[0]}: the note was parsed differently this time; review it again") from e
    except ValueError as e:
        raise BadRequest(422, str(e)) from e
    return {"actions": [json.loads(a.model_dump_json()) for a in acts]}


ROUTES = {"/api/layout": layout, "/api/solve": solve, "/api/import": import_file, "/api/generate": gen,
          "/api/apply": apply, "/api/why": why, "/api/seats": seats, "/api/notes/parse": notes_parse, "/api/notes/confirm": notes_confirm}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            raise BadRequest(413, "body missing or too large")
        try:
            body = json.loads(self.rfile.read(n))
        except json.JSONDecodeError as e:
            raise BadRequest(400, "body is not JSON") from e
        if not isinstance(body, dict):
            raise BadRequest(400, "body must be a JSON object")
        return body

    def do_POST(self) -> None:  # noqa: N802
        try:
            body = self._body()
            if self.path == "/api/solve/stream":
                inst = _instance(body, None)
                return self._stream(lambda sinks: _solve(inst, sinks))
            if self.path == "/api/change/stream":
                return self._stream(_change(body))
            route = ROUTES.get(self.path)
            if route is None:
                return self._send(404, {"error": "unknown route"})
            return self._send(200, route(body))
        except BadRequest as e:
            return self._send(e.code, {"error": str(e)})
        except Exception as e:                     # a local dev tool: show the error rather than hide it
            traceback.print_exc()
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def _stream(self, job) -> None:
        """Server-sent events while the solver runs: the browser sees each decision as it's made."""
        q: queue.Queue = queue.Queue()
        out: dict = {}

        def work():
            try:
                out.update(job([lambda e: q.put(e.model_dump_json())]))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                out["error"] = f"{type(e).__name__}: {e}"
            q.put(None)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        threading.Thread(target=work, daemon=True).start()
        try:
            while (item := q.get()) is not None:
                self.wfile.write(f"data: {item}\n\n".encode())
                self.wfile.flush()
            done = ({"error": out["error"]} if "error" in out else
                    {k: out[k] for k in ("status", "plan", "instance", "diff") if k in out})
            self.wfile.write(f"event: done\ndata: {json.dumps(done)}\n\n".encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass                                    # the browser went away; the solve finishes on its own

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"dev_api {self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")


if __name__ == "__main__":
    print(f"dev API on http://127.0.0.1:{PORT} (Ctrl-C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
