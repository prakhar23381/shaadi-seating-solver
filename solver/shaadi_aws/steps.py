"""Step Functions task handlers (one container image, dispatched on `step`).

  Prepare -> Choice(ok?) -> Parallel[ Map(seed -> Seed) | Greedy ] -> Pick -> Choice(plan?) -> Persist -> Notify
                 \\--------------------------------------------------------------/ no -> Diagnose -> Notify

State between steps is a small context dict of S3 keys, never the instance itself (Step Functions caps state at
256 KB). Every step streams its decision events to the browser (WsPoster) and saves them to S3 as JSONL; Notify
merges the parts into one log per run.

Context: event_id, run_id, prefix, instance_key, anchor_key?, anchor_version?, anchor_instance_key?, seeds,
         params, trigger, mode ("propose" | "reproduce"), reproduce_of?
"""
from __future__ import annotations

import json
import os
import time

from shaadi.canonical import canonicalize, instance_hash
from shaadi.diagnose import diagnose
from shaadi.events import EventLog, Event
from shaadi.greedy import greedy
from shaadi.model import Instance, Plan
from shaadi.plans import diff
from shaadi.portfolio import pick
from shaadi.preprocess import prepare
from shaadi.solve import SolveResult, SolverParams, solve

from .store import Conflict, Store
from .ws import BufferSink, WsPoster

_COLD = True                 # first invocation of this container
_store: Store | None = None


def store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def run_key(ctx: dict, name: str) -> str:
    return f"{ctx['prefix']}runs/{ctx['run_id']}/{name}"


class StepLog:
    """An EventLog wired to the browser and to a JSONL part in S3, for one step of one run."""

    def __init__(self, ctx: dict, source: str):
        self.ctx, self.source = ctx, source
        st = store()
        self.buf = BufferSink()
        self.poster = WsPoster(os.environ.get("WS_ENDPOINT"), st.conns(ctx["event_id"]), ctx["run_id"],
                               ctx["event_id"], on_gone=st.remove_conn)
        self.log = EventLog(ctx["run_id"], sinks=[self.buf, self.poster], source=source)

    def close(self) -> None:
        self.poster.close()
        if self.buf.events:
            store().put_text(run_key(self.ctx, f"events/{self.source}.jsonl"), self.buf.jsonl(), "application/x-ndjson")


def _start_msg(step: str) -> str:
    global _COLD
    how = "cold start (container image with OR-Tools)" if _COLD else "warm container"
    _COLD = False
    return f"Lambda {step}: {how}."


def handler(event: dict, context=None) -> dict:
    """Step Functions passes {"step": name, "ctx": state} (or {"step": "seed", "item": {"ctx", "seed"}})."""
    step = event.get("step")
    ctx = event.get("ctx") or event.get("item") or event
    fn = {"prepare": prepare_step, "seed": seed_step, "greedy": greedy_step, "pick": pick_step,
          "diagnose": diagnose_step, "persist": persist_step, "notify": notify_step, "fail": fail_step,
          "ping": lambda c: {"ok": True}}[step]
    return fn(ctx)


def _load(ctx: dict) -> Instance:
    return Instance.model_validate_json(store().get_bytes(ctx["canonical_key"]))


def _anchor(ctx: dict) -> Plan | None:
    return Plan.model_validate(store().get_json(ctx["anchor_key"])) if ctx.get("anchor_key") else None


def _params(ctx: dict, seed: int, events: bool) -> SolverParams:
    return SolverParams(**{**ctx.get("params", {}), "seed": seed, "events": events})


# -------------------------------------------------------------------------------------------------------- steps
def prepare_step(ctx: dict) -> dict:
    sl = StepLog(ctx, "prepare")
    try:
        L = sl.log
        L.emit("AWS", "step.start", _start_msg("prepare") + f" Step Functions run {ctx['run_id']} started "
               f"({ctx.get('trigger', 'solve')}).")
        t = time.perf_counter()
        inst = canonicalize(Instance.model_validate_json(store().get_bytes(ctx["instance_key"])))
        ih = instance_hash(inst)
        ctx["canonical_key"] = store().put_json(run_key(ctx, "instance.json"), inst.model_dump_json())
        L.emit("AWS", "s3.read", f"S3: loaded the wedding ({len(inst.guests)} guests, {len(inst.venue.zones)} zones) "
               f"and saved its canonical form (hash {ih[:12]}).")
        prep = prepare(inst, L)
        ctx["ok"] = prep.ok
        ctx["instance_hash"] = ih
        ctx["issues"] = [i.model_dump() for i in prep.errors][:20]
        store().update_run(ctx["event_id"], ctx["run_id"], status="solving" if prep.ok else "diagnosing",
                           instance_hash=ih, guests=len(prep.seated), blocks=len(prep.cores))
        if prep.ok:
            L.emit("AWS", "map.start", f"Step Functions: solving with {len(ctx['seeds'])} CP-SAT seeds in parallel "
                   f"Lambdas, plus a greedy baseline ({time.perf_counter() - t:.1f} s to prepare).")
        return ctx
    finally:
        sl.close()


def seed_step(item: dict) -> dict:
    ctx, seed = item["ctx"], int(item["seed"])
    first = seed == ctx["seeds"][0]
    sl = StepLog(ctx, f"seed-{seed}")
    try:
        L = sl.log
        L.emit("AWS", "step.start", _start_msg(f"seed-{seed}") + f" CP-SAT seed {seed}: one worker, "
               "deterministic budgets" + (" (streaming its decisions)." if first else "."))
        inst, anchor = _load(ctx), _anchor(ctx)
        t = time.perf_counter()
        r = solve(inst, _params(ctx, seed, first), L if first else None, anchor=anchor)
        dt = time.perf_counter() - t
        key = store().put_json(run_key(ctx, f"seed-{seed}.json"), r.model_dump_json())
        L.emit("AWS", "step.done", f"Lambda seed-{seed}: {r.status} in {dt:.1f} s; result saved to S3.")
        return {"seed": seed, "key": key, "status": r.status}
    finally:
        sl.close()


def greedy_step(ctx: dict) -> dict:
    sl = StepLog(ctx, "greedy")
    try:
        inst = _load(ctx)
        prep = prepare(inst)
        g = greedy(prep, seed=SolverParams(**ctx.get("params", {})).seed)
        key = store().put_json(run_key(ctx, "greedy.json"), json.dumps({"assignment": g}))
        sl.log.emit("AWS", "step.done", "Lambda greedy: " + ("baseline plan ready." if g else "no greedy plan."))
        return {"key": key, "found": g is not None}
    finally:
        sl.close()


def pick_step(ctx: dict) -> dict:
    sl = StepLog(ctx, "pick")
    try:
        L = sl.log
        seeds_out, greedy_out = ctx.pop("results")
        inst, anchor = _load(ctx), _anchor(ctx)
        prep = prepare(inst)
        seeded = [(o["seed"], SolveResult.model_validate(store().get_json(o["key"])))
                  for o in sorted(seeds_out, key=lambda o: o["seed"])]
        g = store().get_json(greedy_out["key"])["assignment"]
        L.emit("AWS", "step.start", f"Pick best: verifying {len(seeded) + 1} candidates independently.")
        res = pick(prep, seeded, g, SolverParams(**ctx.get("params", {})).seed, log=L, anchor=anchor)
        ctx["result_key"] = store().put_json(run_key(ctx, "result.json"), res.model_dump_json())
        ctx["feasible"] = res.best.status in ("optimal", "feasible")
        ctx["plan_hash"] = res.best.manifest.plan_hash if res.best.manifest else None
        ctx["winner"] = res.winner
        if res.best.manifest:
            store().put_json(run_key(ctx, "manifest.json"), res.best.manifest.model_dump_json())
        return ctx
    finally:
        sl.close()


def diagnose_step(ctx: dict) -> dict:
    sl = StepLog(ctx, "diagnose")
    try:
        sl.log.emit("AWS", "step.start", _start_msg("diagnose") + " No plan: finding a minimal set of conflicting "
                    "rules.")
        inst = _load(ctx)
        d = diagnose(inst, sl.log)
        ctx["diagnosis_key"] = store().put_json(run_key(ctx, "diagnosis.json"), d.model_dump_json())
        store().update_run(ctx["event_id"], ctx["run_id"], status="no_plan", message=d.message[:2000])
        ctx["final"] = {"status": "no_plan", "message": d.message}
        return ctx
    finally:
        sl.close()


def persist_step(ctx: dict) -> dict:
    sl = StepLog(ctx, "persist")
    try:
        L = sl.log
        st = store()
        result = json.loads(st.get_bytes(ctx["result_key"]))
        best = SolveResult.model_validate(result["best"])
        if ctx.get("mode") == "reproduce":
            orig = st.plan(ctx["event_id"], int(ctx["reproduce_of"]))
            match = best.manifest.plan_hash == orig["plan_hash"]
            st.update_run(ctx["event_id"], ctx["run_id"], status="reproduced", plan_hash=best.manifest.plan_hash,
                          match=match, reproduce_of=int(ctx["reproduce_of"]))
            L.emit("VERIFY", "reproduce", f"Reproduced v{ctx['reproduce_of']}: plan hash "
                   f"{'matches' if match else 'DIFFERS'} ({best.manifest.plan_hash[:12]}).")
            ctx["final"] = {"status": "reproduced", "match": match}
            return ctx
        inst = _load(ctx)
        anchor = _anchor(ctx)
        d = None
        if anchor is not None and ctx.get("anchor_instance_key"):
            old = Instance.model_validate_json(st.get_bytes(ctx["anchor_instance_key"]))
            d = diff(old, anchor, inst, best.plan)
        summary = {"trigger": ctx.get("trigger", "solve"), "plan_hash": best.manifest.plan_hash,
                   "anchor_hash": best.manifest.anchor_hash, "instance_key": ctx["canonical_key"],
                   "instance_hash": ctx["instance_hash"], "objective": best.objective, "run_id": ctx["run_id"],
                   "winner": result.get("winner", ""), "anchor_key": ctx.get("anchor_key"),
                   "diff_summary": d.summary if d else "", "moved": len(d.moved) if d else 0,
                   "status_solver": best.status}
        doc = {"assignment": best.assignment, "objective": best.objective,
               "manifest": best.manifest.model_dump(), "stages": [s.model_dump() for s in best.stages],
               "candidates": result.get("candidates", []), "winner": result.get("winner", ""),
               "diff": d.model_dump() if d else None, "instance_key": ctx["canonical_key"],
               "anchor_key": ctx.get("anchor_key"), "run_id": ctx["run_id"], "trigger": ctx.get("trigger", "solve")}
        try:
            v = st.propose(ctx["event_id"], summary, doc, best.manifest.anchor_hash)
        except Conflict as e:
            st.update_run(ctx["event_id"], ctx["run_id"], status="stale", message=str(e))
            L.emit("RUN", "stale", "Discarded: a newer plan was accepted while this one was being solved.")
            ctx["final"] = {"status": "stale"}
            return ctx
        st.update_run(ctx["event_id"], ctx["run_id"], status="proposed", version=v,
                      plan_hash=best.manifest.plan_hash)
        L.emit("AWS", "ddb.write", f"DynamoDB: plan v{v} saved as a proposal (one conditional transaction)."
               + (f" {d.summary}" if d else ""))
        ctx["final"] = {"status": "proposed", "version": v, "plan_hash": best.manifest.plan_hash,
                        "diff": d.summary if d else ""}
        return ctx
    finally:
        sl.close()


def notify_step(ctx: dict) -> dict:
    """Merge the per-step logs into one JSONL per run and tell every open browser the run is done."""
    st = store()
    parts = [k for k in st.list_keys(run_key(ctx, "events/")) if k.endswith(".jsonl")]
    events: list[Event] = []
    for k in parts:
        events += [Event.model_validate_json(line) for line in st.get_bytes(k).decode().splitlines() if line]
    events.sort(key=lambda e: (e.ts, e.source, e.seq))
    st.put_text(run_key(ctx, "events.jsonl"), "".join(e.model_dump_json() + "\n" for e in events),
                "application/x-ndjson")
    final = ctx.get("final", {"status": "done"})
    st.update_run(ctx["event_id"], ctx["run_id"], finished=int(time.time()), events=len(events),
                  log_key=run_key(ctx, "events.jsonl"))
    poster = WsPoster(os.environ.get("WS_ENDPOINT"), st.conns(ctx["event_id"]), ctx["run_id"], ctx["event_id"],
                      on_gone=st.remove_conn)
    log = EventLog(ctx["run_id"], sinks=[poster], source="notify")
    log.emit("AWS", "s3.write", f"S3: decision log saved ({len(events)} events, one JSONL per run).")
    poster.send({"type": "run.done", "event_id": ctx["event_id"], "run_id": ctx["run_id"], **final})
    poster.close()
    return {"run_id": ctx["run_id"], **final}


def fail_step(ctx: dict) -> dict:
    err = ctx.get("error", {})
    st = store()
    st.update_run(ctx["event_id"], ctx["run_id"], status="failed", message=str(err.get("Cause", ""))[:2000])
    poster = WsPoster(os.environ.get("WS_ENDPOINT"), st.conns(ctx["event_id"]), ctx["run_id"], ctx["event_id"])
    poster.send({"type": "run.done", "event_id": ctx["event_id"], "run_id": ctx["run_id"], "status": "failed",
                 "message": "The solve failed. Nothing was changed."})
    poster.close()
    return {"run_id": ctx["run_id"], "status": "failed"}
