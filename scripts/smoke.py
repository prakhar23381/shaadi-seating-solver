"""End-to-end smoke test against the deployed stack (PLAN.md §6.8).

  .venv/bin/python scripts/smoke.py [--stack ShaadiSeating] [--region ap-south-1] [--no-local-check]

Demo sandbox -> import a sheet -> confirm -> solve (watch the WebSocket) -> accept -> 3 late RSVPs -> re-solve ->
accept -> heater fails -> re-solve -> accept -> reproduce v1 -> compare the Lambda plan hash with a local run of the
same container image. Exits non-zero on the first failure.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import boto3
import websockets

ROOT = Path(__file__).resolve().parent.parent


def outputs(stack: str, region: str) -> dict:
    cf = boto3.client("cloudformation", region_name=region)
    return {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]}


class Api:
    def __init__(self, base: str, token: str | None = None):
        self.base, self.token = base.rstrip("/"), token

    def __call__(self, method: str, path: str, body=None, expect=200):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"content-type": "application/json",
                                              **({"authorization": f"Bearer {self.token}"} if self.token else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                code, data = r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            code, data = e.code, json.loads(e.read() or b"{}")
        if code != expect:
            raise SystemExit(f"FAIL {method} {path}: {code} {data}")
        return data


def step(msg: str):
    print(f"\n== {msg}", flush=True)


async def solve_and_watch(api: Api, ws_url: str, eid: str, body: dict, timeout: float = 600) -> dict:
    """Start a run and collect its WebSocket stream until run.done."""
    seen = {"events": 0, "phases": {}, "sources": set(), "done": None}
    async with websockets.connect(f"{ws_url}?event={eid}&token={api.token}", open_timeout=30) as ws:
        run = api("POST", f"/events/{eid}/solve", body)
        print(f"   run {run['run_id']} (anchor v{run['anchor_version']})")
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
            except asyncio.TimeoutError:
                r = api("GET", f"/events/{eid}/runs/{run['run_id']}")["run"]
                print(f"   ... {r['status']}")
                if r["status"] in ("failed",):
                    raise SystemExit(f"FAIL run failed: {r}")
                continue
            if msg.get("run_id") != run["run_id"]:
                continue
            if msg["type"] == "events":
                for e in msg["events"]:
                    seen["events"] += 1
                    seen["phases"][e["phase"]] = seen["phases"].get(e["phase"], 0) + 1
                    seen["sources"].add(e["source"])
                    if e["phase"] in ("AWS", "STAGE", "VERIFY", "DIAG", "RUN"):
                        print(f"   [{e['phase']:6}] {e['message'][:140]}")
            elif msg["type"] == "run.done":
                seen["done"] = msg
                break
    if not seen["done"]:
        raise SystemExit("FAIL no run.done over the WebSocket")
    seen["run_id"] = run["run_id"]
    print(f"   {seen['events']} events over WebSocket, phases {seen['phases']}, "
          f"{time.time() - t0:.0f} s, result {seen['done'].get('status')}")
    return seen


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="ShaadiSeating")
    ap.add_argument("--region", default="ap-south-1")
    ap.add_argument("--no-local-check", action="store_true")
    a = ap.parse_args()
    out = outputs(a.stack, a.region)
    base, ws_url = out["ApiUrl"], out["WsUrl"]

    step("Health")
    print("  ", Api(base)("GET", "/health"))

    step("Demo sandbox")
    sb = Api(base)("POST", "/sandbox")
    api, eid = Api(base, sb["token"]), sb["event_id"]
    ev = api("GET", f"/events/{eid}")
    print(f"   event {eid}: {len(ev['instance']['guests'])} guests, {len(ev['instance']['venue']['zones'])} zones")
    Api(base, "sbx_wrong")("GET", f"/events/{eid}", expect=403)

    step("Import a sheet, then confirm the proposed actions")
    up = api("POST", f"/events/{eid}/uploads", {"filename": "late-additions.csv"})
    csv = ("Name,Age,Side,Household,Notes\n"
           "Kamla Devi,86,bride,devi,#wheelchair\n"
           "Suresh Devi,60,bride,devi,\n"
           "Pinky Arora,29,groom,,@with:Suresh Devi\n")
    urllib.request.urlopen(urllib.request.Request(up["url"], data=csv.encode(), method="PUT"), timeout=30)
    imp = api("POST", f"/events/{eid}/import", {"key": up["key"], "filename": "late-additions.csv"})
    print(f"   parsed {imp['guests']} guests, {len(imp['actions'])} actions, {len(imp['questions'])} questions")
    conf = api("POST", f"/events/{eid}/actions", {"actions": imp["actions"], "expected_version": 1})
    print(f"   confirmed: instance v{conf['instance_version']}")
    api("POST", f"/events/{eid}/actions", {"actions": [], "expected_version": 1}, expect=409)

    step("Solve (3 seeds in parallel Lambdas + greedy)")
    api("POST", "/warm", {})
    s1 = asyncio.run(solve_and_watch(api, ws_url, eid, {"seeds": [1, 2, 3]}))
    assert s1["done"]["status"] == "proposed", s1["done"]
    assert s1["phases"].get("AWS", 0) >= 5, "expected AWS step events"
    assert {"seed-1", "seed-2", "seed-3", "pick"} <= s1["sources"], s1["sources"]
    v1 = s1["done"]["version"]
    api("POST", f"/events/{eid}/plans/{v1}/accept")
    log = api("GET", f"/events/{eid}/runs/{s1['run_id']}/events")["events"]
    print(f"   accepted v{v1}; JSONL log in S3 has {len(log)} events")

    step("3 late RSVPs -> re-solve with fewest moves")
    inst = api("GET", f"/events/{eid}")
    late = sorted(g["id"] for g in inst["instance"]["guests"] if g["rsvp"] == "declined")[:3]
    api("POST", f"/events/{eid}/actions", {"actions": [{"type": "set_rsvp", "guests": late, "rsvp": "confirmed"}],
                                           "expected_version": inst["event"]["instance_version"]})
    s2 = asyncio.run(solve_and_watch(api, ws_url, eid, {"trigger": "3 late RSVPs"}))
    assert s2["done"]["status"] == "proposed", s2["done"]
    print(f"   {s2['done']['diff']}")
    api("POST", f"/events/{eid}/plans/{s2['done']['version']}/accept")

    step("Heater fails -> re-solve")
    inst = api("GET", f"/events/{eid}")
    heater = inst["instance"]["venue"]["heaters"][0]["id"]
    api("POST", f"/events/{eid}/actions", {"actions": [{"type": "set_heater", "heater": heater, "status": "failed"}],
                                           "expected_version": inst["event"]["instance_version"]})
    s3 = asyncio.run(solve_and_watch(api, ws_url, eid, {"trigger": f"heater {heater} failed"}))
    if s3["done"]["status"] == "proposed":
        print(f"   {s3['done']['diff']}")
        api("POST", f"/events/{eid}/plans/{s3['done']['version']}/accept")
        api("POST", f"/events/{eid}/plans/{s3['done']['version']}/accept", expect=409)   # already accepted
    else:
        print(f"   no plan: {s3['done'].get('message', '')[:200]}")

    step("Why here?")
    g = late[0]
    w = api("GET", f"/events/{eid}/why/{g}")
    print(f"   {w['why_here']['summary']}")

    step("Seats within each table, and a guest's find-my-seat link")
    acc = api("GET", f"/events/{eid}")["event"]["accepted"]
    assignment = api("GET", f"/events/{eid}/plans/{acc}")["doc"]["assignment"]
    chairs = api("POST", f"/events/{eid}/seats", {"assignment": assignment})
    placed = {g for t in chairs["tables"].values() for g in [*t["seat"], *t["lap"]]}
    assert placed == set(assignment), "every seated guest gets a chair or a lap"
    tok = api("POST", f"/events/{eid}/seat-links", {})["tokens"][g]
    card = Api(base)("GET", f"/seat/{tok}")
    print(f"   {len(chairs['tables'])} tables; {card['name']} -> table {card['table']}, seat {card['seat']}")
    assert card["seat"] or card["lap"], card

    step(f"Reproduce v{v1}")
    s4 = asyncio.run(_reproduce(api, ws_url, eid, v1))
    assert s4["done"] and s4["done"]["status"] == "reproduced" and s4["done"]["match"] is True, s4["done"]

    if not a.no_local_check:
        step("Same plan hash as a local run of the same container image")
        p = api("GET", f"/events/{eid}/plans/{v1}?with_instance=1")
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            Path(d, "inst.json").write_text(json.dumps(p["instance"]))
            subprocess.run([str(ROOT / "scripts" / "solve-in-container.sh"), "solve", "inst.json", "-o", "plan.json",
                            "--seeds", "1,2,3"], cwd=d, check=True)
            local = json.loads(Path(d, "plan.json").read_text())["manifest"]["plan_hash"]
        print(f"   Lambda {p['plan']['plan_hash'][:16]}  local {local[:16]}")
        assert local == p["plan"]["plan_hash"], "plan hash differs between Lambda and the local container"

    step("Delete the sandbox")
    api("DELETE", f"/events/{eid}")
    api("GET", f"/events/{eid}", expect=404)
    print("\nSMOKE PASSED")
    return 0


async def _reproduce(api: Api, ws_url: str, eid: str, v: int) -> dict:
    seen = {"done": None}
    async with websockets.connect(f"{ws_url}?event={eid}&token={api.token}", open_timeout=30) as ws:
        run = api("POST", f"/events/{eid}/plans/{v}/reproduce")
        t0 = time.time()
        while time.time() - t0 < 600:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
            except asyncio.TimeoutError:
                continue
            if msg.get("run_id") == run["run_id"] and msg["type"] == "run.done":
                seen["done"] = msg
                break
    print(f"   {seen['done']}")
    return seen


if __name__ == "__main__":
    sys.exit(main())
