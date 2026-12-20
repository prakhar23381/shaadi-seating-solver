"""HTTP API (API Gateway HTTP API, payload 2.0). One Lambda, routed by method + path.

  POST   /sandbox                               demo wedding + 24 h token (no login; throttled hard)
  GET    /events                                planner's events
  POST   /events                                new event {name}
  GET    /events/{id}                           event, current instance, plans, recent runs
  DELETE /events/{id}                           delete everything (DynamoDB items and S3 objects)
  POST   /events/{id}/actions                   apply actions {actions, expected_version, resolve?, trigger?}
                                                 (optimistic lock; resolve=true queues a wedding-day re-solve)
  GET    /events/{id}/changes/{v}               a queued wedding-day change: queued, started (run_id), skipped
  POST   /events/{id}/uploads                   presigned S3 PUT for a guest sheet {filename}
  POST   /events/{id}/import                    parse an uploaded sheet {key, filename}: proposed actions + questions
  POST   /events/{id}/solve                     start a run {seeds?, fresh?, trigger?}
  GET    /events/{id}/runs/{run}                run status
  GET    /events/{id}/runs/{run}/events         the run's decision log (JSONL as a JSON list)
  GET    /events/{id}/runs/{run}/diagnosis      why there's no plan
  GET    /events/{id}/plans                     plan versions
  GET    /events/{id}/plans/{v}                 one plan: assignment, objective, diff, manifest
  POST   /events/{id}/plans                     adopt the browser's plan as the accepted one {assignment}
  POST   /events/{id}/plans/{v}/accept|reject|rollback|reproduce
  GET    /events/{id}/why/{guest}?not=Z&version=v   explanation
  POST   /events/{id}/notes/parse               propose rules from guests' notes {items: [{guest, note?}]} (<= 10)
  POST   /events/{id}/notes/confirm             accepted proposals -> actions {guest, note?, accept: [ids]}
  POST   /events/{id}/layout                    place tables + heaters {venue, layout, save?, expected_version?}
  POST   /events/{id}/seats                     each guest's chair at their table {assignment} (in the stored wedding)
  POST   /events/{id}/seat-links                one "find my seat" link token per seated guest (for QR codes)
  GET    /seat/{token}                          public: one guest's table in the accepted plan (no login)
  POST   /warm                                  wake the solver container (cold starts)
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import time

import boto3
from pydantic import ValidationError

from shaadi.actions import ActionList, AddGuests, apply_actions
from shaadi.canonical import instance_hash, plan_hash
from shaadi.explain import why_here, why_not
from shaadi.demo import demo_instance
from shaadi.layout import layout_report
from shaadi.model import Instance, LayoutSpec, Plan, Venue
from shaadi.nl import BedrockExtractor, Cached, parse_note
from shaadi.nl import confirm as confirm_note
from shaadi.nl.llm import PRIMARY_MODEL, SECOND_MODEL
from shaadi.resolve import NameIndex
from shaadi.seats import seat_plan, seat_table
from shaadi.preprocess import prepare
from shaadi.plans import diff
from shaadi.sheet import import_sheet
from shaadi.verify import verify

from .store import Conflict, NotFound, Store

MAX_GUESTS = 1500
MAX_NOTES = 10                 # per request: two model calls per note must fit API Gateway's 29 s
MAX_NOTE_CHARS = 2000
DEFAULT_SEEDS = [1, 2, 3]

_store: Store | None = None
_sfn = None
_lambda = None


def store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def sfn():
    global _sfn
    if _sfn is None:
        _sfn = boto3.client("stepfunctions")
    return _sfn


class HttpError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def respond(status: int, body) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


# ---------------------------------------------------------------------------------------------------------- routing
ROUTES: list[tuple[str, re.Pattern, callable]] = []


def route(method: str, pattern: str):
    rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


def handler(event, context=None) -> dict:
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    stage = event.get("requestContext", {}).get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1:]
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        body = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return respond(400, {"error": "body is not JSON"})
    who = (event.get("requestContext", {}).get("authorizer") or {}).get("lambda") or {}
    query = event.get("queryStringParameters") or {}
    for m, rx, fn in ROUTES:
        mt = rx.match(path)
        if mt and m == method:
            try:
                return respond(200, fn(who=who, body=body, query=query, **mt.groupdict()))
            except HttpError as e:
                return respond(e.status, {"error": str(e), **e.extra})
            except NotFound as e:
                return respond(404, {"error": f"not found: {e}"})
            except Conflict as e:
                return respond(409, {"error": str(e)})
            except ValidationError as e:
                return respond(400, {"error": "invalid input", "details": json.loads(e.json())[:20]})
            except (ValueError, KeyError) as e:
                return respond(400, {"error": str(e)})
    return respond(404, {"error": f"no route {method} {path}"})


def _event(eid: str, who: dict) -> dict:
    """Load an event the caller may touch (404 rather than 403, so ids can't be probed)."""
    meta = store().meta(eid)
    if who.get("kind") == "sandbox" and who.get("event") == eid:
        return meta
    if who.get("kind") == "planner" and meta.get("owner") == who.get("principal") and not meta.get("sandbox"):
        return meta
    raise NotFound(f"event {eid}")


def _public(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k not in ("pk", "sk", "token_hash", "owner")}


def _plan_public(p: dict) -> dict:
    return {k: v for k, v in p.items() if k not in ("pk", "sk")}


# ----------------------------------------------------------------------------------------------------------- events
@route("POST", "/sandbox")
def create_sandbox(who, body, query):
    inst = demo_instance()                            # the measured lawn, laid out (same as the website's replay)
    meta = store().create_event("Demo wedding: Sharma × Verma", inst, sandbox=True)
    token = store().create_sandbox_token(meta)
    return {"token": token, "event_id": meta["id"], "expires_at": meta["expires_at"], "ws_url": os.environ.get("WS_URL")}


@route("GET", "/events")
def list_events(who, body, query):
    if who.get("kind") != "planner":
        return {"events": [{"id": who["event"]}]} if who.get("event") else {"events": []}
    return {"events": [{"id": e["id"], "name": e["name"], "created": e["created"]}
                       for e in store().owned_events(who["principal"])]}


@route("POST", "/events")
def create_event(who, body, query):
    if who.get("kind") != "planner":
        raise HttpError(403, "log in to create events")
    name = str(body.get("name") or "Wedding")[:120]
    meta = store().create_event(name, Instance(event_name=name), owner=who["principal"])
    return {"event": _public(meta)}


@route("GET", "/events/{eid}")
def get_event(who, body, query, eid):
    meta = _event(eid, who)
    inst = store().instance(meta)
    runs = sorted(store().runs(eid), key=lambda r: r["created"], reverse=True)[:10]
    return {"event": _public(meta), "instance": json.loads(inst.model_dump_json()),
            "plans": [_plan_public(p) for p in store().plans(eid)], "runs": runs}


@route("DELETE", "/events/{eid}")
def delete_event(who, body, query, eid):
    _event(eid, who)
    return {"deleted": store().delete_event(eid)}


@route("POST", "/events/{eid}/actions")
def post_actions(who, body, query, eid):
    meta = _event(eid, who)
    acts = ActionList.model_validate({"actions": body.get("actions", [])}).actions
    expected = int(body.get("expected_version", meta["instance_version"]))
    inst = store().instance(meta)
    new, issues = apply_actions(inst, acts)
    if len(new.guests) > MAX_GUESTS:
        raise HttpError(422, f"at most {MAX_GUESTS} guests per wedding")
    errors = [i for i in issues if i.severity == "error"]
    if errors and body.get("strict", True):
        raise HttpError(422, "some actions could not be applied", issues=[i.model_dump() for i in issues])
    if body.get("resolve") and not meta["accepted"]:
        raise HttpError(409, "no accepted plan to re-seat from: adopt or accept one first")
    meta = store().update_instance(eid, expected, new)
    out = {"instance_version": meta["instance_version"], "issues": [i.model_dump() for i in issues],
           "instance_hash": instance_hash(new)}
    if body.get("resolve"):
        trigger = str(body.get("trigger") or "wedding-day change")[:120]
        store().put_change(meta, meta["instance_version"], trigger)
        out["change"] = meta["instance_version"]
    return out


@route("GET", "/events/{eid}/changes/{v}")
def get_change(who, body, query, eid, v):
    _event(eid, who)
    return {"change": store().change(eid, int(v))}


MAX_RELATIONS, MAX_ZONES, MAX_HEATERS = 20_000, 300, 60


@route("POST", "/events/{eid}/instance")
def replace_instance(who, body, query, eid):
    """Replace the wedding with the one the browser holds (the step-by-step flow keeps its wedding client-side and
    syncs it before each server call). Validated in full, size-capped, optimistic lock as for actions."""
    meta = _event(eid, who)
    inst = Instance.model_validate(body.get("instance") or {})
    v = inst.venue
    if len(inst.guests) > MAX_GUESTS or len(inst.relations) > MAX_RELATIONS:
        raise HttpError(413, f"at most {MAX_GUESTS} guests and {MAX_RELATIONS} relations per wedding")
    if len(v.zones) > MAX_ZONES or len(v.heaters) > MAX_HEATERS or len(v.landmarks) > MAX_LANDMARKS or \
            len(v.areas) > MAX_AREAS:
        raise HttpError(413, f"at most {MAX_ZONES} tables, {MAX_HEATERS} heaters, {MAX_LANDMARKS} items and "
                             f"{MAX_AREAS} areas")
    if any(len(g.notes) > MAX_NOTE_CHARS for g in inst.guests):
        raise HttpError(413, f"notes are limited to {MAX_NOTE_CHARS} characters")
    inst = inst.model_copy(update={"venue": v.model_copy(update={"backdrop": None})})   # the image stays in the browser
    expected = int(body.get("expected_version", meta["instance_version"]))
    meta = store().update_instance(eid, expected, inst)
    return {"instance_version": meta["instance_version"], "instance_hash": instance_hash(inst)}


@route("POST", "/events/{eid}/generate")
def generate_guests(who, body, query, eid):
    """A seeded synthetic guest list (not saved): the flow's "random wedding" choice."""
    from shaadi.generator import GenConfig, generate
    _event(eid, who)
    n, seed = int(body.get("guests", 120)), int(body.get("seed", 1))
    if not 10 <= n <= MAX_GUESTS or not 0 <= seed < 2**31:
        raise HttpError(422, f"between 10 and {MAX_GUESTS} guests")
    inst = generate(seed, GenConfig(guests=n))
    return {"guests": [g.model_dump(mode="json") for g in inst.guests],
            "relations": [r.model_dump(mode="json") for r in inst.relations],
            "settings": inst.settings.model_dump(mode="json")}


@route("POST", "/events/{eid}/uploads")
def upload_url(who, body, query, eid):
    meta = _event(eid, who)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", str(body.get("filename", "guests.csv")))[-80:]
    if not name.lower().endswith((".csv", ".xlsx", ".xlsm")):
        raise HttpError(400, "upload a .csv or .xlsx file")
    key = f"{store().prefix(meta)}imports/{secrets.token_hex(4)}-{name}"
    return {"key": key, "url": store().presign_put(key)}


@route("POST", "/events/{eid}/import")
def import_file(who, body, query, eid):
    meta = _event(eid, who)
    key = str(body["key"])
    if not key.startswith(store().prefix(meta) + "imports/"):
        raise HttpError(400, "not an upload for this event")
    data = store().get_bytes(key)
    if len(data) > 5_000_000:
        raise HttpError(413, "sheet too large (5 MB max)")
    res = import_sheet(data, body.get("filename") or key.rsplit("/", 1)[-1])
    if len(res.guests) > MAX_GUESTS:
        raise HttpError(422, f"at most {MAX_GUESTS} guests per wedding")
    actions = ([AddGuests(guests=res.guests)] if res.guests else []) + list(res.actions)
    return {"actions": [json.loads(a.model_dump_json()) for a in actions],
            "questions": [q.model_dump() for q in res.questions],
            "issues": [i.model_dump() for i in res.issues], "unparsed_notes": res.unparsed_notes,
            "guests": len(res.guests)}


# ------------------------------------------------------------------------------------------------------------- runs
def _run_id() -> str:
    return f"r-{int(time.time() * 1000):x}-{secrets.token_hex(3)}"


def start_run(meta: dict, trigger: str, seeds: list[int], *, fresh: bool = False, mode: str = "propose",
              plan: dict | None = None) -> dict:
    eid = meta["id"]
    run_id = _run_id()
    ctx = {"event_id": eid, "run_id": run_id, "prefix": store().prefix(meta), "seeds": seeds, "params": {},
           "trigger": trigger, "mode": mode}
    if plan is not None:                              # reproduce: same instance, same anchor, same seeds
        ctx["instance_key"] = plan["instance_key"]
        ctx["reproduce_of"] = plan["version"]
        if plan.get("anchor_key"):
            ctx["anchor_key"] = plan["anchor_key"]
    else:
        ctx["instance_key"] = meta["instance_key"]
        if meta["accepted"] and not fresh:
            acc = store().plan(eid, meta["accepted"])
            ctx["anchor_key"] = acc["key"]
            ctx["anchor_version"] = acc["version"]
            ctx["anchor_instance_key"] = acc["instance_key"]
    store().put_run(eid, run_id, status="queued", trigger=trigger, seeds=seeds, mode=mode,
                    anchor_version=ctx.get("anchor_version", 0))
    r = sfn().start_execution(stateMachineArn=os.environ["STATE_MACHINE_ARN"], name=run_id, input=json.dumps(ctx))
    store().update_run(eid, run_id, execution=r["executionArn"])
    return {"run_id": run_id, "execution": r["executionArn"], "anchor_version": ctx.get("anchor_version", 0)}


def _seeds(body) -> list[int]:
    seeds = body.get("seeds") or DEFAULT_SEEDS
    if not (isinstance(seeds, list) and 1 <= len(seeds) <= 4 and all(isinstance(s, int) and 1 <= s <= 99
                                                                       for s in seeds)):
        raise HttpError(400, "seeds: 1 to 4 integers between 1 and 99")
    return sorted(set(seeds))


@route("POST", "/events/{eid}/solve")
def post_solve(who, body, query, eid):
    meta = _event(eid, who)
    trigger = str(body.get("trigger") or ("re-solve" if meta["accepted"] else "initial solve"))[:120]
    return start_run(meta, trigger, _seeds(body), fresh=bool(body.get("fresh")))


@route("GET", "/events/{eid}/runs/{run}")
def get_run(who, body, query, eid, run):
    _event(eid, who)
    return {"run": store().run(eid, run)}


@route("GET", "/events/{eid}/runs/{run}/events")
def get_run_events(who, body, query, eid, run):
    meta = _event(eid, who)
    key = f"{store().prefix(meta)}runs/{run}/events.jsonl"
    text = store().get_bytes(key).decode("utf-8")
    return {"events": [json.loads(line) for line in text.splitlines() if line]}


@route("GET", "/events/{eid}/runs/{run}/diagnosis")
def get_diagnosis(who, body, query, eid, run):
    meta = _event(eid, who)
    return {"diagnosis": store().get_json(f"{store().prefix(meta)}runs/{run}/diagnosis.json")}


# ------------------------------------------------------------------------------------------------------------ plans
@route("GET", "/events/{eid}/plans")
def list_plans(who, body, query, eid):
    _event(eid, who)
    return {"plans": [_plan_public(p) for p in store().plans(eid)]}


@route("GET", "/events/{eid}/plans/{v}")
def get_plan(who, body, query, eid, v):
    _event(eid, who)
    p = store().plan(eid, int(v))
    out = {"plan": _plan_public(p), "doc": store().plan_doc(p)}
    if query.get("with_instance"):                 # the exact (canonical) wedding this plan was solved for
        out["instance"] = store().get_json(p["instance_key"])
    return out


@route("POST", "/events/{eid}/plans")
def adopt_plan(who, body, query, eid):
    """The browser owns the wedding: its plan (from any solve, or the demo) becomes the accepted plan that the next
    re-solve is anchored on. The server checks it against the stored wedding first."""
    meta = _event(eid, who)
    assignment = body.get("assignment")
    if not isinstance(assignment, dict) or not all(isinstance(k, str) and isinstance(z, str)
                                                    for k, z in assignment.items()):
        raise HttpError(400, "assignment: an object of guest id -> table id")
    st = store()
    inst = st.instance(meta)
    rep = verify(inst, Plan(assignment=assignment), check_local=False)
    if rep.violations:
        raise HttpError(422, "this plan breaks a rule for the stored wedding",
                        violations=[x.model_dump() for x in rep.violations[:10]])
    h = plan_hash(assignment)
    if meta["accepted"]:
        cur = st.plan(eid, meta["accepted"])
        if cur["plan_hash"] == h and cur["instance_key"] == meta["instance_key"]:
            return {"accepted": meta["accepted"], "plan_hash": h}
    summary = {"trigger": "adopted from the browser", "plan_hash": h, "instance_key": meta["instance_key"],
               "objective": rep.objective, "moved": 0}
    doc = {"assignment": assignment, "objective": rep.objective, "instance_key": meta["instance_key"],
           "trigger": "adopted from the browser"}
    return {"accepted": st.adopt(eid, summary, doc), "plan_hash": h}


@route("POST", "/events/{eid}/seats")
def seats(who, body, query, eid):
    """Chairs within each table for a plan of the stored wedding: a small exact solve per table (shaadi.seats)."""
    meta = _event(eid, who)
    assignment = body.get("assignment")
    if not isinstance(assignment, dict) or not all(isinstance(k, str) and isinstance(z, str)
                                                    for k, z in assignment.items()):
        raise HttpError(400, "assignment: an object of guest id -> table id")
    inst = store().instance(meta)
    known = {z.id for z in inst.venue.zones}
    return seat_plan(inst, {g: z for g, z in assignment.items() if z in known}).model_dump(mode="json")


@route("POST", "/events/{eid}/seat-links")
def seat_links(who, body, query, eid):
    meta = _event(eid, who)
    if not meta["accepted"]:
        raise HttpError(409, "no accepted plan yet: adopt or accept one first")
    st = store()
    plan = st.plan_doc(st.plan(eid, meta["accepted"]))
    return {"tokens": st.seat_tokens(meta, sorted(plan["assignment"]))}


@route("GET", "/seat/{token}")
def seat(who, body, query, token):
    """What a guest sees after scanning their QR code: their own name and table, where it is, and the stage. Read from
    the accepted plan every time, so a re-seat on the day moves them on their phone too. Nobody else's name."""
    if not re.fullmatch(r"[0-9a-f]{24}", token):
        raise NotFound("seat link")
    st = store()
    link = st.seat_link(token)
    meta = st.meta(link["event_id"])
    if not meta["accepted"]:
        raise NotFound("seat link")
    p = st.plan(meta["id"], meta["accepted"])
    plan = st.plan_doc(p)
    inst = st.instance(meta, p["instance_key"])
    g = next((x for x in inst.guests if x.id == link["guest"]), None)
    zid = plan["assignment"].get(link["guest"])
    z = next((x for x in inst.venue.zones if x.id == zid), None)
    if g is None:
        raise NotFound("seat link")
    v = inst.venue
    chair, lap = None, False
    if z is not None:
        ts = seat_table(prepare(inst), plan["assignment"], z.id)
        chair, lap = ts.seat.get(g.id), g.id in ts.lap
    return {"event": inst.event_name, "name": g.name,
            "table": (z.name or z.id) if z else None, "seat": chair, "lap": lap,
            "table_at": {"x": z.x, "y": z.y, "w": z.w or 15} if z else None,
            "venue": {"width": v.width, "depth": v.depth},
            "landmarks": [{"kind": l.kind, "x": l.x, "y": l.y, "w": l.w, "h": l.h, "name": l.name}
                          for l in v.landmarks if l.kind in ("stage", "entrance", "washroom")],
            "tables": [{"x": t.x, "y": t.y, "w": t.w or 15} for t in v.zones if t.status == "active"],
            "updated": p.get("accepted_at") or p.get("created")}


@route("POST", "/events/{eid}/plans/{v}/accept")
def accept_plan(who, body, query, eid, v):
    _event(eid, who)
    store().accept(eid, int(v))
    return {"accepted": int(v)}


@route("POST", "/events/{eid}/plans/{v}/reject")
def reject_plan(who, body, query, eid, v):
    _event(eid, who)
    store().reject(eid, int(v))
    return {"rejected": int(v)}


@route("POST", "/events/{eid}/plans/{v}/rollback")
def rollback_plan(who, body, query, eid, v):
    meta = _event(eid, who)
    st = store()
    old = st.plan(eid, int(v))
    d = None
    if meta["accepted"]:
        cur = st.plan(eid, meta["accepted"])
        d = diff(st.instance(meta, cur["instance_key"]), Plan.model_validate(st.plan_doc(cur)),
                 st.instance(meta, old["instance_key"]), Plan.model_validate(st.plan_doc(old)))
    n = st.rollback(eid, int(v), d.model_dump() if d else None)
    return {"accepted": n, "diff": d.summary if d else ""}


@route("POST", "/events/{eid}/plans/{v}/reproduce")
def reproduce_plan(who, body, query, eid, v):
    meta = _event(eid, who)
    p = store().plan(eid, int(v))
    doc = store().plan_doc(p)
    seeds = doc.get("manifest", {}).get("params", {}).get("portfolio_seeds") or DEFAULT_SEEDS
    return start_run(meta, f"reproduce v{v}", seeds, mode="reproduce", plan=p)


@route("GET", "/events/{eid}/why/{guest}")
def why(who, body, query, eid, guest):
    meta = _event(eid, who)
    st = store()
    v = int(query.get("version") or meta["accepted"] or meta["latest_proposal"] or 0)
    if not v:
        raise HttpError(404, "no plan yet")
    p = st.plan(eid, v)
    inst = st.instance(meta, p["instance_key"])
    plan = Plan.model_validate(st.plan_doc(p))
    if query.get("not"):
        return {"version": v, "why_not": why_not(inst, plan, guest, query["not"]).model_dump()}
    return {"version": v, "why_here": why_here(inst, plan, guest).model_dump()}


# ------------------------------------------------------------------------------------------------------------ notes
class S3Cache:
    """Model answers, kept with the event (deleted with it) so a parse can be replayed exactly."""

    def __init__(self, meta: dict):
        self.prefix = store().prefix(meta) + "nl-cache/"

    def get(self, key: str):
        try:
            return store().get_json(self.prefix + key + ".json")
        except NotFound:
            return None

    def put(self, key: str, value: dict) -> None:
        store().put_json(self.prefix + key + ".json", value)


_bedrock = {}


def _extractor(meta: dict, model: str) -> Cached:
    if model not in _bedrock:
        _bedrock[model] = BedrockExtractor(model)
    return Cached(_bedrock[model], S3Cache(meta), model=model)


def _note_items(body: dict, inst: Instance) -> list[tuple[str, str]]:
    items = body.get("items") or []
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_NOTES:
        raise HttpError(400, f"send 1 to {MAX_NOTES} items")
    gmap = {g.id: g for g in inst.guests}
    out = []
    for it in items:
        gid = str(it.get("guest", ""))
        if gid not in gmap:
            raise HttpError(404, f"no guest {gid}")
        note = it.get("note")
        note = gmap[gid].notes if note is None else str(note)
        if len(note) > MAX_NOTE_CHARS:
            raise HttpError(413, f"notes are limited to {MAX_NOTE_CHARS} characters")
        out.append((gid, note))
    return out


def _parse_all(meta: dict, inst: Instance, items: list[tuple[str, str]]) -> list:
    from concurrent.futures import ThreadPoolExecutor
    index = NameIndex(inst.guests)
    primary = _extractor(meta, PRIMARY_MODEL)
    second = _extractor(meta, SECOND_MODEL) if SECOND_MODEL else None
    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(lambda it: parse_note(it[1], it[0], inst.guests, primary, second=second, index=index),
                             items))


@route("POST", "/events/{eid}/notes/parse")
def parse_notes(who, body, query, eid):
    meta = _event(eid, who)
    inst = store().instance(meta)
    res = _parse_all(meta, inst, _note_items(body, inst))
    # which reader answered: the Bedrock model, or the rule reader it falls back to when Bedrock refuses
    used_bedrock = any((r.extractors.get(PRIMARY_MODEL) or {}).get("ok") for r in res)
    return {"instance_version": meta["instance_version"], "extractor": "bedrock" if used_bedrock else "rules",
            "results": [r.to_json() for r in res]}


@route("POST", "/events/{eid}/notes/confirm")
def confirm_notes(who, body, query, eid):
    """Re-parses the note (replayed from the cache, so the same proposals and ids) and returns the accepted ones as
    actions for POST /actions. Proposals the checks rejected can't be accepted."""
    meta = _event(eid, who)
    inst = store().instance(meta)
    [(gid, note)] = _note_items({"items": [{"guest": body.get("guest"), "note": body.get("note")}]}, inst)
    [res] = _parse_all(meta, inst, [(gid, note)])
    accept = [str(x) for x in body.get("accept") or []]
    try:
        acts = confirm_note(res, accept, by=who.get("principal") or who.get("kind", "?"))
    except KeyError as e:
        raise HttpError(409, f"{e.args[0]}: the note was parsed differently this time; review it again")
    except ValueError as e:
        raise HttpError(422, str(e))
    return {"actions": [json.loads(a.model_dump_json()) for a in acts],
            "instance_version": meta["instance_version"]}


MAX_LANDMARKS, MAX_AREAS, MAX_TABLE_TYPES = 60, 30, 8


@route("POST", "/events/{eid}/layout")
def post_layout(who, body, query, eid):
    """Place tables and heaters for this wedding's guests in the venue sent (its tables, if any, are replaced). With
    save=true and a usable layout, the laid-out venue becomes the next instance version (optimistic lock)."""
    meta = _event(eid, who)
    venue = Venue.model_validate(body.get("venue") or {})
    spec = LayoutSpec.model_validate(body.get("layout") or {})
    if len(venue.landmarks) > MAX_LANDMARKS or len(venue.areas) > MAX_AREAS or len(spec.table_types) > MAX_TABLE_TYPES:
        raise HttpError(413, f"at most {MAX_LANDMARKS} items, {MAX_AREAS} areas and {MAX_TABLE_TYPES} table types")
    # The floor-plan image stays in the browser; tables (and heaters, if the solver places them) are recomputed.
    venue = venue.model_copy(update={"backdrop": None, "zones": [],
                                     "heaters": venue.heaters if spec.heaters_available is None else []})
    inst = store().instance(meta)
    inst = inst.model_copy(update={"venue": venue, "layout": spec})
    out, report = layout_report(inst, run_id=f"layout-{eid}")
    report["instance_version"] = meta["instance_version"]
    if body.get("save"):
        if report["status"] != "ok" or not (report["check"] or {}).get("ok"):
            raise HttpError(422, "this layout can't be saved: " + report["message"], layout=report)
        expected = int(body.get("expected_version", meta["instance_version"]))
        report["instance_version"] = store().update_instance(eid, expected, out)["instance_version"]
        report["instance_hash"] = instance_hash(out)
    return report


@route("POST", "/warm")
def warm(who, body, query):
    global _lambda
    _lambda = _lambda or boto3.client("lambda")
    fn = os.environ.get("SOLVER_FUNCTION")
    if fn:
        _lambda.invoke(FunctionName=fn, InvocationType="Event", Payload=json.dumps({"step": "ping"}).encode())
    return {"warming": bool(fn)}
