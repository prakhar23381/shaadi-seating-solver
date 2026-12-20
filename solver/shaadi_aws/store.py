"""Storage: one DynamoDB table (single-table design) plus S3 for documents.

Items (pk / sk):
  EVENT#<id> / META             name, owner, sandbox, instance_version, instance_key, accepted, latest_proposal,
                                next_plan, token_hash, expires_at (sandboxes)
  EVENT#<id> / PLAN#<v:05d>     plan summary; the full plan document is in S3 at `key`
  EVENT#<id> / RUN#<run_id>     a solve: status, trigger, execution, version produced, timings
  EVENT#<id> / CONN#<conn_id>   a WebSocket connection watching this event
  CONN#<conn_id> / META         reverse lookup for $disconnect
  OWNER#<sub> / EVENT#<id>      events a planner owns
  TOKEN#<sha256> / META         demo sandbox token -> event

Every plan transition is one DynamoDB transaction with conditions, mirroring `shaadi.plans.PlanBook`: only the latest
proposal can be accepted, a result anchored on anything but the accepted plan is stale, history is never rewritten.
Instance edits use optimistic locking on `instance_version`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from shaadi.model import Instance

SANDBOX_TTL_S = 24 * 3600
CONN_TTL_S = 2 * 3600


class Conflict(Exception):
    """A conditional write failed: someone else changed the event first, or the request is stale."""


class NotFound(Exception):
    pass


def now() -> int:
    return int(time.time())


def plain(x):
    """DynamoDB numbers come back as Decimal: turn them into int/float, recursively."""
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral_value() else float(x)
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [plain(v) for v in x]
    return x


def ddb_safe(x):
    """DynamoDB rejects Python floats: store them as Decimal."""
    if isinstance(x, float):
        return Decimal(str(x))
    if isinstance(x, dict):
        return {k: ddb_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [ddb_safe(v) for v in x]
    return x


def _typed(item: dict) -> dict:
    # The resource's low-level client (Store.client) serialises plain Python values itself.
    return ddb_safe(item)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def plan_sk(v: int) -> str:
    return f"PLAN#{v:05d}"


class Store:
    def __init__(self, table: str | None = None, bucket: str | None = None, ddb=None, s3=None):
        self.ddb = ddb or boto3.resource("dynamodb")
        self.client = self.ddb.meta.client
        self.table_name = table or os.environ["TABLE_NAME"]
        self.t = self.ddb.Table(self.table_name)
        self.bucket = bucket or os.environ["BUCKET_NAME"]
        self.s3 = s3 or boto3.client("s3")

    # ------------------------------------------------------------------------------------------------------ S3
    def put_text(self, key: str, text: str, content_type: str = "application/json") -> str:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=text.encode("utf-8"), ContentType=content_type)
        return key

    def put_json(self, key: str, obj) -> str:
        return self.put_text(key, obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))

    def get_bytes(self, key: str) -> bytes:
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                raise NotFound(key) from e
            raise

    def get_json(self, key: str):
        return json.loads(self.get_bytes(key))

    def list_keys(self, prefix: str) -> list[str]:
        keys, token = [], None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kw["ContinuationToken"] = token
            r = self.s3.list_objects_v2(**kw)
            keys += [o["Key"] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return keys
            token = r["NextContinuationToken"]

    def presign_put(self, key: str, expires: int = 600) -> str:
        return self.s3.generate_presigned_url("put_object", Params={"Bucket": self.bucket, "Key": key},
                                              ExpiresIn=expires)

    # -------------------------------------------------------------------------------------------------- events
    @staticmethod
    def prefix(meta: dict) -> str:
        # Sandbox data lives under sandbox/, which an S3 lifecycle rule expires after a day.
        return f"{'sandbox/' if meta.get('sandbox') else ''}events/{meta['id']}/"

    def create_event(self, name: str, instance: Instance, owner: str | None = None, sandbox: bool = False) -> dict:
        eid = "e-" + secrets.token_hex(6)
        meta = {"pk": f"EVENT#{eid}", "sk": "META", "id": eid, "name": name, "owner": owner or "",
                "sandbox": sandbox, "created": now(), "instance_version": 1, "accepted": 0, "latest_proposal": 0,
                "next_plan": 1}
        if sandbox:
            meta["expires_at"] = now() + SANDBOX_TTL_S
        meta["instance_key"] = self.put_json(self.prefix(meta) + "instance/v1.json", instance.model_dump_json())
        self.t.put_item(Item=meta, ConditionExpression="attribute_not_exists(pk)")
        if owner and not sandbox:
            self.t.put_item(Item={"pk": f"OWNER#{owner}", "sk": f"EVENT#{eid}", "id": eid, "name": name,
                                  "created": meta["created"]})
        return plain(meta)

    def meta(self, eid: str) -> dict:
        item = self.t.get_item(Key={"pk": f"EVENT#{eid}", "sk": "META"}, ConsistentRead=True).get("Item")
        if not item or (item.get("expires_at") and int(item["expires_at"]) < now()):
            raise NotFound(f"event {eid}")
        return plain(item)

    def owned_events(self, owner: str) -> list[dict]:
        r = self.t.query(KeyConditionExpression=Key("pk").eq(f"OWNER#{owner}"))
        return [plain(i) for i in r.get("Items", [])]

    def instance(self, meta: dict, key: str | None = None) -> Instance:
        return Instance.model_validate_json(self.get_bytes(key or meta["instance_key"]))

    def update_instance(self, eid: str, expected_version: int, inst: Instance) -> dict:
        meta = self.meta(eid)
        if meta["instance_version"] != expected_version:
            raise Conflict(f"event changed: now at version {meta['instance_version']}, you sent {expected_version}")
        v = expected_version + 1
        key = self.put_json(self.prefix(meta) + f"instance/v{v}.json", inst.model_dump_json())
        try:
            self.t.update_item(Key={"pk": f"EVENT#{eid}", "sk": "META"},
                               UpdateExpression="SET instance_version = :v, instance_key = :k",
                               ConditionExpression="instance_version = :e",
                               ExpressionAttributeValues={":v": v, ":k": key, ":e": expected_version})
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("event changed while saving; reload and retry") from e
            raise
        return {**meta, "instance_version": v, "instance_key": key}

    def delete_event(self, eid: str) -> int:
        meta = self.meta(eid)
        items = self._query_all(f"EVENT#{eid}")
        with self.t.batch_writer() as bw:
            for it in items:
                bw.delete_item(Key={"pk": it["pk"], "sk": it["sk"]})
                if it["sk"].startswith("CONN#"):
                    bw.delete_item(Key={"pk": it["sk"], "sk": "META"})
            if meta.get("owner"):
                bw.delete_item(Key={"pk": f"OWNER#{meta['owner']}", "sk": f"EVENT#{eid}"})
            if meta.get("token_hash"):
                bw.delete_item(Key={"pk": f"TOKEN#{meta['token_hash']}", "sk": "META"})
        keys = self.list_keys(self.prefix(meta))
        for i in range(0, len(keys), 1000):
            self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]]})
        return len(items) + len(keys)

    def _query_all(self, pk: str, begins: str | None = None) -> list[dict]:
        cond = Key("pk").eq(pk) & Key("sk").begins_with(begins) if begins else Key("pk").eq(pk)
        out, kw = [], {"KeyConditionExpression": cond, "ConsistentRead": True}
        while True:
            r = self.t.query(**kw)
            out += r.get("Items", [])
            if "LastEvaluatedKey" not in r:
                return [plain(i) for i in out]
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    # ------------------------------------------------------------------------------------------ sandbox tokens
    def create_sandbox_token(self, meta: dict) -> str:
        token = "sbx_" + secrets.token_urlsafe(24)
        h = token_hash(token)
        self.t.put_item(Item={"pk": f"TOKEN#{h}", "sk": "META", "event": meta["id"],
                              "expires_at": meta["expires_at"]})
        self.t.update_item(Key={"pk": f"EVENT#{meta['id']}", "sk": "META"}, UpdateExpression="SET token_hash = :h",
                           ExpressionAttributeValues={":h": h})
        return token

    def resolve_token(self, token: str) -> str | None:
        item = self.t.get_item(Key={"pk": f"TOKEN#{token_hash(token)}", "sk": "META"}).get("Item")
        if not item or int(item["expires_at"]) < now():        # TTL deletion is lazy: check expiry ourselves
            return None
        return item["event"]

    # ----------------------------------------------------------------------------------------------------- runs
    def put_run(self, eid: str, run_id: str, **fields) -> None:
        self.t.put_item(Item=ddb_safe({"pk": f"EVENT#{eid}", "sk": f"RUN#{run_id}", "run_id": run_id,
                                       "created": now(), **fields}), ConditionExpression="attribute_not_exists(pk)")

    def update_run(self, eid: str, run_id: str, **fields) -> None:
        names = {f"#{k}": k for k in fields}
        values = {f":{k}": ddb_safe(v) for k, v in fields.items()}
        self.t.update_item(Key={"pk": f"EVENT#{eid}", "sk": f"RUN#{run_id}"},
                           UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
                           ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def run(self, eid: str, run_id: str) -> dict:
        item = self.t.get_item(Key={"pk": f"EVENT#{eid}", "sk": f"RUN#{run_id}"}, ConsistentRead=True).get("Item")
        if not item:
            raise NotFound(f"run {run_id}")
        return plain(item)

    def runs(self, eid: str) -> list[dict]:
        return self._query_all(f"EVENT#{eid}", "RUN#")

    # ---------------------------------------------------------------------------------------------------- plans
    def plans(self, eid: str) -> list[dict]:
        return self._query_all(f"EVENT#{eid}", "PLAN#")

    def plan(self, eid: str, v: int) -> dict:
        item = self.t.get_item(Key={"pk": f"EVENT#{eid}", "sk": plan_sk(v)}, ConsistentRead=True).get("Item")
        if not item:
            raise NotFound(f"plan v{v}")
        return plain(item)

    def plan_doc(self, item: dict) -> dict:
        return self.get_json(item["key"])

    def _tx(self, ops: list[dict]) -> None:
        try:
            self.client.transact_write_items(TransactItems=ops)
        except ClientError as e:
            if e.response["Error"]["Code"] in ("TransactionCanceledException", "ConditionalCheckFailedException"):
                raise Conflict("the plan changed while you were looking at it; reload") from e
            raise

    def _update(self, pk: str, sk: str, expr: str, cond: str, values: dict, names: dict | None = None) -> dict:
        op = {"TableName": self.table_name, "Key": _typed({"pk": pk, "sk": sk}), "UpdateExpression": expr,
              "ConditionExpression": cond, "ExpressionAttributeValues": _typed(values)}
        if names:
            op["ExpressionAttributeNames"] = names
        return {"Update": op}

    def propose(self, eid: str, summary: dict, doc: dict, anchor_hash: str | None) -> int:
        """Store a solver result as the newest proposal. Refused (Conflict) if it is stale."""
        meta = self.meta(eid)
        acc, lp, v = meta["accepted"], meta["latest_proposal"], meta["next_plan"]
        if acc:
            cur = self.plan(eid, acc)
            if anchor_hash != cur["plan_hash"]:
                raise Conflict("stale result: it was not anchored on the current accepted plan")
        key = self.put_json(self.prefix(meta) + f"plans/v{v:05d}.json", {**doc, "version": v})
        item = {"pk": f"EVENT#{eid}", "sk": plan_sk(v), "version": v, "parent": acc, "status": "proposed",
                "key": key, "created": now(), **summary}
        ops = [self._update(f"EVENT#{eid}", "META", "SET next_plan = :n, latest_proposal = :v",
                            "next_plan = :v AND accepted = :acc AND latest_proposal = :lp",
                            {":n": v + 1, ":v": v, ":acc": acc, ":lp": lp}),
               {"Put": {"TableName": self.table_name, "Item": _typed(item),
                        "ConditionExpression": "attribute_not_exists(pk)"}}]
        if lp:
            ops.append(self._update(f"EVENT#{eid}", plan_sk(lp), "SET #s = :sup", "#s = :prop",
                                    {":sup": "superseded", ":prop": "proposed"}, {"#s": "status"}))
        self._tx(ops)
        return v

    def accept(self, eid: str, v: int) -> None:
        meta = self.meta(eid)
        p = self.plan(eid, v)
        if p["status"] != "proposed" or meta["latest_proposal"] != v:
            raise Conflict(f"v{v} is {p['status']}; only the latest proposal can be accepted")
        acc = meta["accepted"]
        ops = [self._update(f"EVENT#{eid}", "META", "SET accepted = :v, latest_proposal = :z",
                            "latest_proposal = :v AND accepted = :acc", {":v": v, ":z": 0, ":acc": acc}),
               self._update(f"EVENT#{eid}", plan_sk(v), "SET #s = :a, accepted_at = :t", "#s = :p",
                            {":a": "accepted", ":p": "proposed", ":t": now()}, {"#s": "status"})]
        if acc:
            ops.append(self._update(f"EVENT#{eid}", plan_sk(acc), "SET #s = :sup", "#s = :a",
                                    {":sup": "superseded", ":a": "accepted"}, {"#s": "status"}))
        self._tx(ops)

    def adopt(self, eid: str, summary: dict, doc: dict) -> int:
        """Make a plan made elsewhere (the browser's) the accepted plan: proposed on top of the current one, then
        accepted, so later re-solves are anchored on exactly what the planner sees."""
        meta = self.meta(eid)
        anchor = self.plan(eid, meta["accepted"])["plan_hash"] if meta["accepted"] else None
        v = self.propose(eid, summary, doc, anchor)
        self.accept(eid, v)
        return v

    # ---------------------------------------------------------------------------------------------- seat links
    # "Find my seat": one link per guest. The token is an HMAC of the guest id under a random per-event key, so it is
    # stable (a printed QR keeps working after a re-seat) and unguessable; only its SHA-256 is stored.
    def seat_tokens(self, meta: dict, guests: list[str]) -> dict[str, str]:
        key = meta.get("seat_key")
        if not key:
            key = secrets.token_hex(16)
            try:
                self.t.update_item(Key={"pk": f"EVENT#{meta['id']}", "sk": "META"}, UpdateExpression="SET seat_key = :k",
                                   ConditionExpression="attribute_not_exists(seat_key)",
                                   ExpressionAttributeValues={":k": key})
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                key = self.meta(meta["id"])["seat_key"]          # another request set it first: use theirs
        out = {}
        with self.t.batch_writer() as bw:
            for g in guests:
                tok = hmac.new(bytes.fromhex(key), g.encode(), hashlib.sha256).hexdigest()[:24]
                out[g] = tok
                item = {"pk": f"SEAT#{hashlib.sha256(tok.encode()).hexdigest()}", "sk": "META",
                        "event_id": meta["id"], "guest": g}
                if meta.get("expires_at"):
                    item["expires_at"] = meta["expires_at"]
                bw.put_item(Item=ddb_safe(item))
        return out

    def seat_link(self, token: str) -> dict:
        item = self.t.get_item(Key={"pk": f"SEAT#{hashlib.sha256(token.encode()).hexdigest()}", "sk": "META"}).get("Item")
        if not item or (item.get("expires_at") and int(item["expires_at"]) < now()):
            raise NotFound("seat link")
        return plain(item)

    # -------------------------------------------------------------------------------------------------- changes
    # A wedding-day change (heater failed, late RSVPs) is an item of its own: the table's stream carries its INSERT
    # through EventBridge Pipes to a bus, a rule queues it in SQS, and a consumer starts the re-solve.
    def put_change(self, meta: dict, version: int, summary: str) -> None:
        item = {"pk": f"EVENT#{meta['id']}", "sk": f"CHANGE#{version:06d}", "event_id": meta["id"],
                "version": version, "summary": summary, "status": "queued", "created": now()}
        if meta.get("expires_at"):
            item["expires_at"] = meta["expires_at"]
        self.t.put_item(Item=ddb_safe(item))

    def change(self, eid: str, version: int) -> dict:
        item = self.t.get_item(Key={"pk": f"EVENT#{eid}", "sk": f"CHANGE#{version:06d}"},
                               ConsistentRead=True).get("Item")
        if not item:
            raise NotFound(f"change {version}")
        return plain(item)

    def claim_change(self, eid: str, version: int, status: str, **fields) -> bool:
        """Move a queued change on, once: SQS may deliver a message twice, and only one delivery may act on it."""
        names = {"#s": "status", **{f"#{k}": k for k in fields}}
        values = {":q": "queued", ":s": status, **{f":{k}": ddb_safe(v) for k, v in fields.items()}}
        try:
            self.t.update_item(Key={"pk": f"EVENT#{eid}", "sk": f"CHANGE#{version:06d}"},
                               UpdateExpression="SET #s = :s" + "".join(f", #{k} = :{k}" for k in fields),
                               ConditionExpression="#s = :q", ExpressionAttributeNames=names,
                               ExpressionAttributeValues=values)
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def reject(self, eid: str, v: int) -> None:
        p = self.plan(eid, v)
        if p["status"] != "proposed":
            raise Conflict(f"v{v} is {p['status']}; only a proposal can be rejected")
        self._tx([self._update(f"EVENT#{eid}", "META", "SET latest_proposal = :z", "latest_proposal = :v",
                               {":z": 0, ":v": v}),
                  self._update(f"EVENT#{eid}", plan_sk(v), "SET #s = :r", "#s = :p",
                               {":r": "rejected", ":p": "proposed"}, {"#s": "status"})])

    def rollback(self, eid: str, v: int, diff: dict | None = None) -> int:
        """Make an earlier accepted plan current again, as a new accepted version."""
        meta = self.meta(eid)
        old = self.plan(eid, v)
        if old["status"] not in ("superseded", "accepted"):
            raise Conflict(f"v{v} was never accepted")
        acc, lp, n = meta["accepted"], meta["latest_proposal"], meta["next_plan"]
        if acc == v:
            return v
        cur = self.plan(eid, acc) if acc else None
        doc = self.plan_doc(old)
        key = self.put_json(self.prefix(meta) + f"plans/v{n:05d}.json",
                            {**doc, "version": n, "diff": diff, "rollback_of": v})
        item = {k: val for k, val in old.items() if k not in ("pk", "sk", "accepted_at")}
        item.update({"pk": f"EVENT#{eid}", "sk": plan_sk(n), "version": n, "parent": acc, "status": "accepted",
                     "trigger": f"rollback to v{v}", "key": key, "created": now(), "accepted_at": now(),
                     "anchor_hash": cur["plan_hash"] if cur else None,
                     "diff_summary": (diff or {}).get("summary", "")})
        ops = [self._update(f"EVENT#{eid}", "META", "SET accepted = :n, next_plan = :n1, latest_proposal = :z",
                            "accepted = :acc AND next_plan = :n AND latest_proposal = :lp",
                            {":n": n, ":n1": n + 1, ":z": 0, ":acc": acc, ":lp": lp}),
               {"Put": {"TableName": self.table_name, "Item": _typed(item),
                        "ConditionExpression": "attribute_not_exists(pk)"}}]
        if acc:
            ops.append(self._update(f"EVENT#{eid}", plan_sk(acc), "SET #s = :sup", "#s = :a",
                                    {":sup": "superseded", ":a": "accepted"}, {"#s": "status"}))
        if lp:
            ops.append(self._update(f"EVENT#{eid}", plan_sk(lp), "SET #s = :sup", "#s = :p",
                                    {":sup": "superseded", ":p": "proposed"}, {"#s": "status"}))
        self._tx(ops)
        return n

    # ------------------------------------------------------------------------------------- WebSocket connections
    def add_conn(self, eid: str, conn_id: str) -> None:
        exp = now() + CONN_TTL_S
        self.t.put_item(Item={"pk": f"EVENT#{eid}", "sk": f"CONN#{conn_id}", "conn": conn_id, "expires_at": exp})
        self.t.put_item(Item={"pk": f"CONN#{conn_id}", "sk": "META", "event": eid, "expires_at": exp})

    def remove_conn(self, conn_id: str) -> None:
        item = self.t.get_item(Key={"pk": f"CONN#{conn_id}", "sk": "META"}).get("Item")
        if item:
            self.t.delete_item(Key={"pk": f"EVENT#{item['event']}", "sk": f"CONN#{conn_id}"})
        self.t.delete_item(Key={"pk": f"CONN#{conn_id}", "sk": "META"})

    def conns(self, eid: str) -> list[str]:
        return [i["conn"] for i in self._query_all(f"EVENT#{eid}", "CONN#") if int(i.get("expires_at", 0)) > now()]
