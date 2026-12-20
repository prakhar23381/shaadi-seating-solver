"""AWS handlers against moto: storage and plan lifecycle, the HTTP API, auth, the WebSocket poster, and the whole
Step Functions pipeline run step by step in-process."""
import json
import time

import boto3
import jwt
import pytest
from conftest import make_instance
from cryptography.hazmat.primitives.asymmetric import rsa
from moto import mock_aws

from shaadi.events import EventLog
from shaadi.generator import GenConfig, generate
from shaadi.portfolio import run_portfolio
from shaadi.solve import SolverParams

FAST = {"budget_warmth": 2, "budget_social": 2, "budget_rest": 1, "budget_moves": 2, "lns_iters_social": 20,
        "lns_iters_rest": 5, "lns_iters_moves": 10}


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TABLE_NAME", "t")
    monkeypatch.setenv("BUCKET_NAME", "shaadi-test-bucket")
    monkeypatch.delenv("WS_ENDPOINT", raising=False)
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="ap-south-1")
        ddb.create_table(TableName="t", KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                                                   {"AttributeName": "sk", "KeyType": "RANGE"}],
                         AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                               {"AttributeName": "sk", "AttributeType": "S"}],
                         BillingMode="PAY_PER_REQUEST")
        boto3.client("s3", region_name="ap-south-1").create_bucket(
            Bucket="shaadi-test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        sf = boto3.client("stepfunctions", region_name="ap-south-1")
        arn = sf.create_state_machine(name="m", definition=json.dumps({"StartAt": "x", "States": {
            "x": {"Type": "Pass", "End": True}}}), roleArn="arn:aws:iam::123456789012:role/r")["stateMachineArn"]
        monkeypatch.setenv("STATE_MACHINE_ARN", arn)
        from shaadi_aws import api, auth, steps, wsconnect
        for mod in (api, auth, steps, wsconnect):
            monkeypatch.setattr(mod, "_store", None)
        monkeypatch.setattr(api, "_sfn", None)
        from shaadi_aws.store import Store
        yield Store()


def call(method, path, body=None, who=None, query=None):
    from shaadi_aws.api import handler
    ev = {"requestContext": {"http": {"method": method}, "stage": "$default",
                             "authorizer": {"lambda": who} if who else None},
          "rawPath": path, "body": json.dumps(body) if body is not None else None, "queryStringParameters": query}
    r = handler(ev)
    return r["statusCode"], json.loads(r["body"])


def sandbox():
    code, out = call("POST", "/sandbox")
    assert code == 200
    from shaadi_aws.auth import authorizer
    a = authorizer({"headers": {"Authorization": f"Bearer {out['token']}"}})
    assert a["isAuthorized"]
    return out["event_id"], a["context"]


# ------------------------------------------------------------------------------------------------------ storage
def test_plan_lifecycle_in_dynamodb_matches_planbook(aws):
    st = aws
    meta = st.create_event("W", make_instance([{"id": "a", "name": "A"}], [{"id": "T", "capacity": 2}]))
    eid = meta["id"]
    v1 = st.propose(eid, {"plan_hash": "h1", "instance_key": meta["instance_key"]}, {"assignment": {"a": "T"}}, None)
    st.accept(eid, v1)
    from shaadi_aws.store import Conflict
    with pytest.raises(Conflict, match="stale"):
        st.propose(eid, {"plan_hash": "h2"}, {"assignment": {}}, anchor_hash="not-h1")
    v2 = st.propose(eid, {"plan_hash": "h2"}, {"assignment": {}}, anchor_hash="h1")
    v3 = st.propose(eid, {"plan_hash": "h3"}, {"assignment": {}}, anchor_hash="h1")
    assert st.plan(eid, v2)["status"] == "superseded"
    with pytest.raises(Conflict):
        st.accept(eid, v2)
    st.reject(eid, v3)
    assert st.meta(eid)["accepted"] == v1 and st.meta(eid)["latest_proposal"] == 0
    v4 = st.propose(eid, {"plan_hash": "h4"}, {"assignment": {}}, anchor_hash="h1")
    st.accept(eid, v4)
    assert st.plan(eid, v1)["status"] == "superseded"
    v5 = st.rollback(eid, v1)
    assert st.meta(eid)["accepted"] == v5 and st.plan(eid, v5)["trigger"] == f"rollback to v{v1}"
    assert st.plan(eid, v4)["status"] == "superseded"
    assert st.plan_doc(st.plan(eid, v5))["assignment"] == {"a": "T"}


def test_optimistic_lock_on_instance_edits(aws):
    st = aws
    meta = st.create_event("W", make_instance([{"id": "a", "name": "A"}], [{"id": "T", "capacity": 2}]))
    inst = st.instance(meta)
    st.update_instance(meta["id"], 1, inst)
    from shaadi_aws.store import Conflict
    with pytest.raises(Conflict):
        st.update_instance(meta["id"], 1, inst)


# ---------------------------------------------------------------------------------------------------------- API
def test_sandbox_edit_and_isolation(aws):
    eid, who = sandbox()
    code, ev = call("GET", f"/events/{eid}", who=who)
    assert code == 200 and len(ev["instance"]["guests"]) == 150
    assert "token_hash" not in ev["event"] and "owner" not in ev["event"]
    g = ev["instance"]["guests"][0]["id"]
    code, out = call("POST", f"/events/{eid}/actions",
                     {"actions": [{"type": "set_rsvp", "guests": [g], "rsvp": "declined"}], "expected_version": 1},
                     who=who)
    assert code == 200 and out["instance_version"] == 2
    code, _ = call("POST", f"/events/{eid}/actions",
                   {"actions": [{"type": "set_rsvp", "guests": [g], "rsvp": "confirmed"}], "expected_version": 1},
                   who=who)
    assert code == 409                                      # stale edit refused
    other, who2 = sandbox()
    assert call("GET", f"/events/{eid}", who=who2)[0] == 404   # another sandbox can't see it
    assert call("GET", f"/events/{eid}", who={"kind": "planner", "principal": "x"})[0] == 404


def test_sandbox_starts_in_the_measured_demo_lawn(aws):
    eid, who = sandbox()
    v = call("GET", f"/events/{eid}", who=who)[1]["instance"]["venue"]
    assert (v["width"], v["depth"]) == (360, 280) and len(v["zones"]) == 16 and all(z["w"] for z in v["zones"])


def test_layout_endpoint_previews_then_saves(aws):
    eid, who = sandbox()
    ev = call("GET", f"/events/{eid}", who=who)[1]
    venue, spec = ev["instance"]["venue"], ev["instance"]["layout"]
    # move the stage to the east wall: a different, asymmetric room
    for lm in venue["landmarks"]:
        if lm["kind"] == "stage":
            lm.update(x=330, y=140, w=50, h=120)
    code, out = call("POST", f"/events/{eid}/layout", {"venue": venue, "layout": spec}, who=who)
    assert code == 200, out
    assert out["status"] == "ok" and out["check"]["ok"], out
    assert out["events"][0]["kind"] == "layout.start" and out["venue"]["zones"]
    assert out["instance_version"] == 1                     # a preview saves nothing
    assert call("GET", f"/events/{eid}", who=who)[1]["event"]["instance_version"] == 1
    code, saved = call("POST", f"/events/{eid}/layout", {"venue": venue, "layout": spec, "save": True,
                                                         "expected_version": 1}, who=who)
    assert code == 200 and saved["instance_version"] == 2
    stored = call("GET", f"/events/{eid}", who=who)[1]["instance"]["venue"]
    assert stored["zones"] == out["venue"]["zones"]          # deterministic: the preview is what was saved
    code, _ = call("POST", f"/events/{eid}/layout", {"venue": venue, "layout": spec, "save": True,
                                                     "expected_version": 1}, who=who)
    assert code == 409                                       # stale save refused


def test_layout_endpoint_refuses_bad_input(aws):
    eid, who = sandbox()
    ev = call("GET", f"/events/{eid}", who=who)[1]
    venue, spec = ev["instance"]["venue"], ev["instance"]["layout"]
    small = {**venue, "width": 150, "depth": 120, "landmarks": [l for l in venue["landmarks"] if l["kind"] == "stage"]}
    small["landmarks"][0].update(x=75, y=30)
    code, out = call("POST", f"/events/{eid}/layout", {"venue": small, "layout": spec, "save": True}, who=who)
    assert code == 422 and out["layout"]["status"] == "no_room"
    assert call("POST", f"/events/{eid}/layout", {"venue": venue, "layout": {"table_types": []}}, who=who)[0] == 400
    many = {**venue, "landmarks": venue["landmarks"] * 10}
    assert call("POST", f"/events/{eid}/layout", {"venue": many, "layout": spec}, who=who)[0] == 413
    assert call("POST", f"/events/{eid}/layout", {"venue": venue, "layout": spec},
                who={"kind": "planner", "principal": "x"})[0] == 404


def test_bad_actions_and_guest_cap(aws):
    eid, who = sandbox()
    code, out = call("POST", f"/events/{eid}/actions", {"actions": [{"type": "nope"}]}, who=who)
    assert code == 400
    many = [{"id": f"x{i}", "name": f"X {i}"} for i in range(1400)]
    code, out = call("POST", f"/events/{eid}/actions", {"actions": [{"type": "add_guests", "guests": many}]}, who=who)
    assert code == 422 and "1500" in out["error"]


def test_import_sheet_returns_proposed_actions(aws):
    eid, who = sandbox()
    code, up = call("POST", f"/events/{eid}/uploads", {"filename": "guests.csv"}, who=who)
    assert code == 200 and up["url"].startswith("https://")
    csv = "Name,Age,Notes\nKamla Sharma,84,#wheelchair\nRohan Sharma,26,@with:Kamla Sharma\n"
    aws.put_text(up["key"], csv, "text/csv")
    code, out = call("POST", f"/events/{eid}/import", {"key": up["key"], "filename": "guests.csv"}, who=who)
    assert code == 200 and out["guests"] == 2
    assert out["actions"][0]["type"] == "add_guests"
    code, _ = call("POST", f"/events/{eid}/import", {"key": "events/other/imports/x.csv"}, who=who)
    assert code == 400


def test_planner_events_and_delete(aws):
    me = {"kind": "planner", "principal": "sub-1"}
    code, out = call("POST", "/events", {"name": "Riya weds Aman"}, who=me)
    assert code == 200
    eid = out["event"]["id"]
    assert [e["id"] for e in call("GET", "/events", who=me)[1]["events"]] == [eid]
    assert call("GET", f"/events/{eid}", who={"kind": "planner", "principal": "sub-2"})[0] == 404
    assert call("DELETE", f"/events/{eid}", who=me)[0] == 200
    assert call("GET", f"/events/{eid}", who=me)[0] == 404
    assert call("GET", "/events", who=me)[1]["events"] == []
    assert call("POST", "/events", {"name": "x"}, who={"kind": "sandbox", "event": "e"})[0] == 403


def test_solve_starts_an_execution(aws):
    eid, who = sandbox()
    code, out = call("POST", f"/events/{eid}/solve", {"seeds": [1, 2]}, who=who)
    assert code == 200 and out["run_id"].startswith("r-")
    run = call("GET", f"/events/{eid}/runs/{out['run_id']}", who=who)[1]["run"]
    assert run["status"] == "queued" and run["seeds"] == [1, 2] and run["execution"]
    assert call("POST", f"/events/{eid}/solve", {"seeds": [1, 2, 3, 4, 5]}, who=who)[0] == 400


# --------------------------------------------------------------------------------------------------------- auth
def test_cognito_tokens_are_verified():
    from shaadi_aws.auth import verify_cognito
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class FakeJwks:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": key.public_key()})()

    iss = "https://cognito-idp.ap-south-1.amazonaws.com/pool"
    good = jwt.encode({"sub": "u1", "iss": iss, "exp": int(time.time()) + 60, "token_use": "id", "aud": "client"},
                      key, algorithm="RS256")
    kw = {"jwk_client": FakeJwks(), "pool_id": "pool", "client_id": "client", "region": "ap-south-1"}
    assert verify_cognito(good, **kw)["sub"] == "u1"
    wrong_aud = jwt.encode({"sub": "u1", "iss": iss, "exp": int(time.time()) + 60, "token_use": "id", "aud": "x"},
                           key, algorithm="RS256")
    assert verify_cognito(wrong_aud, **kw) is None
    expired = jwt.encode({"sub": "u1", "iss": iss, "exp": int(time.time()) - 1, "token_use": "id", "aud": "client"},
                         key, algorithm="RS256")
    assert verify_cognito(expired, **kw) is None
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({"sub": "u1", "iss": iss, "exp": int(time.time()) + 60, "token_use": "id", "aud": "client"},
                        other, algorithm="RS256")
    assert verify_cognito(forged, **kw) is None


def test_bad_or_expired_sandbox_token_is_refused(aws):
    from shaadi_aws.auth import authorizer
    assert authorizer({"headers": {"authorization": "Bearer sbx_nope"}}) == {"isAuthorized": False}
    assert authorizer({"headers": {}}) == {"isAuthorized": False}
    eid, who = sandbox()
    aws.t.update_item(Key={"pk": f"EVENT#{eid}", "sk": "META"}, UpdateExpression="SET expires_at = :e",
                      ExpressionAttributeValues={":e": int(time.time()) - 1})
    assert call("GET", f"/events/{eid}", who=who)[0] == 404


def test_websocket_connect_checks_the_token(aws):
    from shaadi_aws.wsconnect import handler
    eid, who = sandbox()
    tok = aws.t.get_item(Key={"pk": f"EVENT#{eid}", "sk": "META"})["Item"]["token_hash"]
    assert tok
    ev = lambda route, q=None: {"requestContext": {"routeKey": route, "connectionId": "c1"},
                                "queryStringParameters": q}
    assert handler(ev("$connect", {"event": eid, "token": "sbx_wrong"}))["statusCode"] == 401
    code, out = call("POST", "/sandbox")
    assert handler(ev("$connect", {"event": eid, "token": out["token"]}))["statusCode"] == 403   # other sandbox


# ------------------------------------------------------------------------------------------------- WebSocket poster
def test_poster_batches_and_drops_gone_connections():
    from shaadi_aws.ws import WsPoster

    class Gone(Exception):
        pass

    class Client:
        exceptions = type("E", (), {"GoneException": Gone})
        def __init__(self):
            self.sent = []
        def post_to_connection(self, ConnectionId, Data):
            if ConnectionId == "dead":
                raise Gone()
            self.sent.append((ConnectionId, json.loads(Data)))

    c, gone = Client(), []
    p = WsPoster("x", ["live", "dead"], "r1", "e1", on_gone=gone.append, client=c, batch_s=0.05)
    log = EventLog("r1", sinks=[p], source="seed-1")
    for i in range(100):
        log.emit("MOVE", "x", f"m{i}")
    p.send({"type": "run.done"})
    p.close()
    events = [e for _, m in c.sent if m["type"] == "events" for e in m["events"]]
    assert [e["message"] for e in events] == [f"m{i}" for i in range(100)]          # all, in order
    assert all(len(m.get("events", [])) <= 40 for _, m in c.sent)
    assert c.sent[-1][1]["type"] == "run.done"
    assert gone == ["dead"] and all(cid == "live" for cid, _ in c.sent)


# ------------------------------------------------------------------------------------------------------ pipeline
def run_pipeline(st, eid, seeds=(1, 2), params=None, trigger="initial solve"):
    """Drive the steps exactly as the state machine does."""
    from shaadi_aws import api
    from shaadi_aws.steps import handler as step
    meta = st.meta(eid)
    started = {}
    orig = api.sfn
    api._sfn = type("S", (), {"start_execution": lambda self, **kw: started.update(kw) or {"executionArn": "arn"}})()
    try:
        out = api.start_run(meta, trigger, list(seeds))
    finally:
        api._sfn = None
    ctx = json.loads(started["input"])
    ctx["params"] = params or FAST
    ctx = step({"step": "prepare", "ctx": ctx})
    if ctx["ok"]:
        seeds_out = [step({"step": "seed", "item": {"ctx": ctx, "seed": s}}) for s in ctx["seeds"]]
        ctx["results"] = [seeds_out, step({"step": "greedy", "ctx": ctx})]
        ctx = step({"step": "pick", "ctx": ctx})
        ctx = step({"step": "persist" if ctx["feasible"] else "diagnose", "ctx": ctx})
    else:
        ctx = step({"step": "diagnose", "ctx": ctx})
    done = step({"step": "notify", "ctx": ctx})
    return out["run_id"], ctx, done


def test_pipeline_proposes_the_same_plan_as_a_local_run(aws):
    st = aws
    inst = generate(5, GenConfig(guests=60))
    eid = st.create_event("W", inst, sandbox=True)["id"]
    run_id, ctx, done = run_pipeline(st, eid)
    assert done["status"] == "proposed" and done["version"] == 1
    local = run_portfolio(inst, seeds=[1, 2], base=SolverParams(**FAST))
    assert st.plan(eid, 1)["plan_hash"] == local.best.manifest.plan_hash
    run = st.run(eid, run_id)
    assert run["status"] == "proposed" and run["events"] > 10
    log = st.get_bytes(run["log_key"]).decode().splitlines()
    sources = {json.loads(line)["source"] for line in log}
    assert {"prepare", "seed-1", "seed-2", "greedy", "pick", "persist"} <= sources
    assert any(json.loads(line)["phase"] == "AWS" for line in log)
    prefix = st.prefix(st.meta(eid))
    assert f"{prefix}runs/{run_id}/manifest.json" in st.list_keys(prefix)


def test_pipeline_resolve_accept_and_reproduce(aws):
    st = aws
    inst = generate(6, GenConfig(guests=60))
    eid = st.create_event("W", inst, sandbox=True)["id"]
    run_pipeline(st, eid)
    st.accept(eid, 1)
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:3]
    from shaadi.actions import SetRsvp, apply_actions
    st.update_instance(eid, 1, apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])[0])
    _, ctx, done = run_pipeline(st, eid, trigger="3 late RSVPs")
    assert done["status"] == "proposed" and done["version"] == 2
    p2 = st.plan(eid, 2)
    assert p2["anchor_hash"] == st.plan(eid, 1)["plan_hash"] and "3 newly seated" in p2["diff_summary"]
    # reproduce v2: same instance, same anchor, same seeds -> same hash
    from shaadi_aws import api
    from shaadi_aws.steps import handler as step
    started = {}
    api._sfn = type("S", (), {"start_execution": lambda self, **kw: started.update(kw) or {"executionArn": "a"}})()
    try:
        api.reproduce_plan({"kind": "sandbox", "event": eid}, {}, {}, eid, "2")
    finally:
        api._sfn = None
    rctx = json.loads(started["input"])
    rctx["params"] = FAST
    rctx = step({"step": "prepare", "ctx": rctx})
    rctx["results"] = [[step({"step": "seed", "item": {"ctx": rctx, "seed": s}}) for s in rctx["seeds"]],
                       step({"step": "greedy", "ctx": rctx})]
    rctx = step({"step": "pick", "ctx": rctx})
    out = step({"step": "persist", "ctx": rctx})
    assert out["final"] == {"status": "reproduced", "match": True}


def test_pipeline_diagnoses_an_impossible_wedding(aws):
    st = aws
    inst = make_instance(
        [{"id": "a", "name": "Bua"}, {"id": "b", "name": "Mausi"}, {"id": "c", "name": "Chachi"}],
        [{"id": "T1", "capacity": 4, "indoor": True}, {"id": "T2", "capacity": 4, "indoor": True}],
        relations=[{"a": "a", "b": "b", "kind": "keep_apart"}, {"a": "b", "b": "c", "kind": "keep_apart"},
                   {"a": "a", "b": "c", "kind": "keep_apart"}])
    eid = st.create_event("W", inst, sandbox=True)["id"]
    run_id, ctx, done = run_pipeline(st, eid)
    assert done["status"] == "no_plan" and "Add 1 table." in done["message"]
    assert st.run(eid, run_id)["status"] == "no_plan"
    assert st.meta(eid)["next_plan"] == 1                                 # nothing proposed


# ------------------------------------------------------------------------------------------------------------ notes
def test_note_parse_confirm_and_apply(aws, monkeypatch):
    from shaadi.nl import ExtractError, Extraction, RawProposal
    from shaadi.nl.llm import PRIMARY_MODEL, SECOND_MODEL
    from shaadi_aws import api
    eid, who = sandbox()
    _, ev = call("GET", f"/events/{eid}", who=who)
    me, other = ev["instance"]["guests"][0], next(g for g in ev["instance"]["guests"][1:]
                                                  if g["rsvp"] != "declined" and len(g["name"].split()) > 1)
    note = f"{other['name']} ke saath mat bithana."

    class Model:
        def __init__(self, model, out):
            self.model, self.out, self.calls = model, out, 0

        def extract(self, n, owner, roster):
            self.calls += 1
            if isinstance(self.out, Exception):
                raise self.out
            assert set(roster[0]) == {"id", "name", "side", "household"}     # privacy-minimal roster
            return Extraction(model=self.model, proposals=self.out)

    primary = Model(PRIMARY_MODEL, [RawProposal(kind="apart", quote=note.rstrip("."), other_id=other["id"],
                                                other_as_written=other["name"], strength="prefer", weight=3)])
    second = Model("m2", ExtractError("AccessDeniedException"))
    assert SECOND_MODEL is None                                                  # off by default
    monkeypatch.setattr(api, "SECOND_MODEL", "m2")                               # but works when configured
    monkeypatch.setattr(api, "_bedrock", {PRIMARY_MODEL: primary, "m2": second})

    code, out = call("POST", f"/events/{eid}/notes/parse", {"items": [{"guest": me["id"], "note": note}]}, who)
    assert code == 200, out
    [res] = out["results"]
    [p] = res["proposals"]
    assert p["status"] == "no_issues" and p["action"]["weight"] == -3 and "different tables" in p["text"]
    assert res["extractors"]["m2"]["ok"] is False
    assert aws.list_keys(aws.prefix(aws.meta(eid)) + "nl-cache/")               # answer kept with the event

    code, conf = call("POST", f"/events/{eid}/notes/confirm", {"guest": me["id"], "note": note, "accept": [p["id"]]},
                      who)
    assert code == 200 and primary.calls == 1                                    # replayed, not asked again
    [act] = conf["actions"]
    assert act["source"]["confirmed_by"] and act["source"]["channel"] == "note"
    code, applied = call("POST", f"/events/{eid}/actions", {"actions": conf["actions"],
                                                            "expected_version": conf["instance_version"]}, who)
    assert code == 200 and applied["instance_version"] == conf["instance_version"] + 1
    assert call("POST", f"/events/{eid}/notes/confirm", {"guest": me["id"], "note": note, "accept": ["zzz"]},
                who)[0] == 409
    assert call("POST", f"/events/{eid}/notes/parse", {"items": [{"guest": me["id"]}] * 11}, who)[0] == 400


def test_browser_wedding_replaces_the_stored_one(aws):
    """The step-by-step flow keeps the wedding in the browser and syncs it before each call."""
    eid, who = sandbox()
    _, ev = call("GET", f"/events/{eid}", who=who)
    inst, v = ev["instance"], ev["event"]["instance_version"]
    inst["guests"] = inst["guests"][:20]
    inst["relations"] = [r for r in inst["relations"] if {r["a"], r["b"]} <= {g["id"] for g in inst["guests"]}]
    inst["venue"]["backdrop"] = {"url": "data:image/png;base64,AAAA", "x": 0, "y": 0, "w": 10, "h": 10, "opacity": 50}
    code, out = call("POST", f"/events/{eid}/instance", {"instance": inst, "expected_version": v}, who)
    assert code == 200 and out["instance_version"] == v + 1, out
    _, ev = call("GET", f"/events/{eid}", who=who)
    assert len(ev["instance"]["guests"]) == 20 and ev["instance"]["venue"]["backdrop"] is None
    # stale version, oversized and malformed weddings are refused
    assert call("POST", f"/events/{eid}/instance", {"instance": inst, "expected_version": v}, who)[0] == 409
    big = {**inst, "guests": [{**inst["guests"][0], "id": f"x{i}"} for i in range(1501)]}
    assert call("POST", f"/events/{eid}/instance", {"instance": big}, who)[0] == 413
    long = {**inst, "guests": [{**inst["guests"][0], "notes": "a" * 2001}] + inst["guests"][1:]}
    assert call("POST", f"/events/{eid}/instance", {"instance": long}, who)[0] == 413
    assert call("POST", f"/events/{eid}/instance", {"instance": {"guests": "nope"}}, who)[0] == 400
    # another sandbox can't touch it
    _, other = sandbox()
    assert call("POST", f"/events/{eid}/instance", {"instance": inst}, other)[0] == 404


def test_generate_returns_a_seeded_guest_list(aws):
    eid, who = sandbox()
    code, a = call("POST", f"/events/{eid}/generate", {"guests": 40, "seed": 7}, who)
    assert code == 200 and len(a["guests"]) == 40
    assert call("POST", f"/events/{eid}/generate", {"guests": 40, "seed": 7}, who)[1] == a      # deterministic
    assert call("POST", f"/events/{eid}/generate", {"guests": 5}, who)[0] == 422
    assert call("POST", f"/events/{eid}/generate", {"guests": 1501}, who)[0] == 422
    assert call("POST", f"/events/{eid}/generate", {"guests": 40}, None)[0] == 404


def test_note_parse_says_which_reader_answered(aws, monkeypatch):
    from shaadi.nl import ExtractError
    from shaadi.nl.llm import PRIMARY_MODEL
    from shaadi_aws import api

    class Refused:
        model = PRIMARY_MODEL

        def extract(self, *a):
            raise ExtractError("AccessDeniedException: not available for this account")

    monkeypatch.setattr(api, "_bedrock", {PRIMARY_MODEL: Refused()})
    eid, who = sandbox()
    _, ev = call("GET", f"/events/{eid}", who=who)
    me, other = ev["instance"]["guests"][0], ev["instance"]["guests"][5]
    code, out = call("POST", f"/events/{eid}/notes/parse",
                     {"items": [{"guest": me["id"], "note": f"{other['name']} se door rakhna, must"}]}, who)
    assert code == 200 and out["extractor"] == "rules", out
    assert out["results"][0]["proposals"], "the rule reader still reads the note"


def test_wedding_day_change_flows_from_the_table_to_a_re_solve(aws):
    """Adopt the browser's plan, record a change, and let the SQS consumer start one anchored re-solve."""
    from shaadi.model import Instance
    from shaadi.solve import solve
    from shaadi_aws import changes
    eid, who = sandbox()
    _, ev = call("GET", f"/events/{eid}", who=who)
    inst = Instance.model_validate(ev["instance"])
    v0 = ev["event"]["instance_version"]
    plan = solve(inst, SolverParams(**FAST)).assignment
    # a change before any accepted plan is refused: there's nothing to re-seat from
    acts = [{"type": "set_heater", "heater": inst.venue.heaters[0].id, "status": "failed"}]
    assert call("POST", f"/events/{eid}/actions", {"actions": acts, "expected_version": v0, "resolve": True},
                who)[0] == 409
    _, ev = call("GET", f"/events/{eid}", who=who)
    assert ev["event"]["instance_version"] == v0                    # and the refused change wasn't saved
    # a broken plan can't be adopted; the real one can, and adopting it again is a no-op
    gone = {g: "nowhere" for g in plan}
    assert call("POST", f"/events/{eid}/plans", {"assignment": gone}, who)[0] == 422
    code, a = call("POST", f"/events/{eid}/plans", {"assignment": plan}, who)
    assert code == 200, a
    assert call("POST", f"/events/{eid}/plans", {"assignment": plan}, who)[1]["accepted"] == a["accepted"]
    _, ev = call("GET", f"/events/{eid}", who=who)
    v0 = ev["event"]["instance_version"]
    code, out = call("POST", f"/events/{eid}/actions", {"actions": acts, "expected_version": v0, "resolve": True,
                                                        "trigger": "heater H1 failed"}, who)
    assert code == 200 and out["change"] == v0 + 1, out
    _, c = call("GET", f"/events/{eid}/changes/{out['change']}", who=who)
    assert c["change"]["status"] == "queued" and c["change"]["summary"] == "heater H1 failed"

    def msg(v, mid="m"):
        return {"messageId": mid, "body": json.dumps({"detail-type": "WeddingChanged",
                                                      "detail": {"event_id": eid, "version": str(v)}})}
    # SQS delivers the same message twice, plus junk: exactly one run starts, anchored on the adopted plan
    r = changes.handler({"Records": [msg(out["change"]), msg(out["change"], "m2"), {"messageId": "x", "body": "{"}]})
    assert len(r["started"]) == 1
    assert changes.handler({"Records": [msg(out["change"])]})["started"] == []
    _, c = call("GET", f"/events/{eid}/changes/{out['change']}", who=who)
    assert c["change"]["status"] == "started"
    run = aws.run(eid, c["change"]["run_id"])
    assert run["anchor_version"] == a["accepted"] and "heater H1 failed" in run["trigger"]
    # a change overtaken by a newer edit is skipped, not solved
    _, ev = call("GET", f"/events/{eid}", who=who)
    v1 = ev["event"]["instance_version"]
    _, o1 = call("POST", f"/events/{eid}/actions", {"actions": [], "expected_version": v1, "resolve": True}, who)
    call("POST", f"/events/{eid}/actions", {"actions": [], "expected_version": o1["change"]}, who)
    assert changes.handler({"Records": [msg(o1["change"])]})["started"] == []
    _, c = call("GET", f"/events/{eid}/changes/{o1['change']}", who=who)
    assert c["change"]["status"] == "skipped"


def test_find_my_seat_links_follow_the_accepted_plan(aws):
    from shaadi.model import Instance
    from shaadi.solve import solve
    eid, who = sandbox()
    assert call("POST", f"/events/{eid}/seat-links", {}, who)[0] == 409             # nothing accepted yet
    _, ev = call("GET", f"/events/{eid}", who=who)
    inst = Instance.model_validate(ev["instance"])
    plan = solve(inst, SolverParams(**FAST)).assignment
    assert call("POST", f"/events/{eid}/plans", {"assignment": plan}, who)[0] == 200
    code, out = call("POST", f"/events/{eid}/seat-links", {}, who)
    assert code == 200 and set(out["tokens"]) == set(plan)
    g = sorted(plan)[0]
    tok = out["tokens"][g]
    # stable across calls (a printed QR keeps working), and the token itself isn't stored
    assert call("POST", f"/events/{eid}/seat-links", {}, who)[1]["tokens"][g] == tok
    assert not aws.t.get_item(Key={"pk": f"SEAT#{tok}", "sk": "META"}).get("Item")
    code, s = call("GET", f"/seat/{tok}")                                            # public: no login
    names = {z.id: z.name or z.id for z in inst.venue.zones}
    assert code == 200 and s["table"] == names[plan[g]] and s["name"] == next(x.name for x in inst.guests if x.id == g)
    assert "guests" not in s and all("name" not in t for t in s["tables"])          # nobody else's name
    # the chair matches the planner's seat plan for the same plan
    code, sp = call("POST", f"/events/{eid}/seats", {"assignment": plan}, who)
    assert code == 200 and s["seat"] == sp["tables"][plan[g]]["seat"].get(g) and not s["lap"]
    assert {x for t in sp["tables"].values() for x in (*t["seat"], *t["lap"])} == set(plan)
    # a new accepted plan moves the guest on their phone
    other = next(z for z in names if z != plan[g])
    moved = dict(plan)
    moved[g] = other
    if call("POST", f"/events/{eid}/plans", {"assignment": moved}, who)[0] == 200:
        assert call("GET", f"/seat/{tok}")[1]["table"] == names[other]
    assert call("GET", "/seat/" + "0" * 24)[0] == 404 and call("GET", "/seat/nope")[0] == 404
