"""Wedding-day changes, event-driven: DynamoDB stream -> EventBridge Pipes (only CHANGE# inserts) -> event bus ->
rule -> SQS (a short delivery delay) -> this consumer -> a re-solve run anchored on the accepted plan.

The queue debounces: messages for one wedding that arrive together collapse to the newest change, and a change that
is no longer the wedding's current version is skipped (a newer one is on its way). Each change is claimed with a
conditional write, so a message SQS delivers twice starts one run.
"""
from __future__ import annotations

import json

from .api import start_run, store

SEEDS = [1]                    # a re-seat should come back fast; the anchor already gives a good start


def _change_of(record: dict) -> tuple[str, int] | None:
    """(event id, version) from an SQS record whose body is the EventBridge event the pipe published."""
    try:
        detail = json.loads(record["body"])["detail"]
        return str(detail["event_id"]), int(detail["version"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def handler(event: dict, context=None) -> dict:
    newest: dict[str, int] = {}
    for rec in event.get("Records", []):
        c = _change_of(rec)
        if c is None:
            print(json.dumps({"skipped": "unreadable message", "id": rec.get("messageId")}))
            continue
        eid, v = c
        newest[eid] = max(v, newest.get(eid, 0))
    st = store()
    started = []
    for eid, v in sorted(newest.items()):
        try:
            meta = st.meta(eid)
            change = st.change(eid, v)
        except Exception as e:                       # noqa: BLE001  (the sandbox expired, or was deleted)
            print(json.dumps({"skipped": str(e), "event": eid, "version": v}))
            continue
        if meta["instance_version"] != v:
            st.claim_change(eid, v, "skipped", reason=f"superseded by version {meta['instance_version']}")
            continue
        if not meta["accepted"]:
            st.claim_change(eid, v, "skipped", reason="no accepted plan to re-seat from")
            continue
        if not st.claim_change(eid, v, "starting"):
            continue                                 # another delivery of this message already acted on it
        run = start_run(meta, f"wedding-day change: {change['summary']}", SEEDS)
        st.t.update_item(Key={"pk": f"EVENT#{eid}", "sk": f"CHANGE#{v:06d}"},
                         UpdateExpression="SET #s = :s, run_id = :r", ExpressionAttributeNames={"#s": "status"},
                         ExpressionAttributeValues={":s": "started", ":r": run["run_id"]})
        started.append({"event": eid, "version": v, "run": run["run_id"]})
    print(json.dumps({"started": started}))
    return {"started": started}
