"""WebSocket API routes: $connect (auth + subscribe to one wedding), $disconnect, $default (ping)."""
from __future__ import annotations

from .auth import identify
from .store import NotFound, Store

_store: Store | None = None


def handler(event, context=None) -> dict:
    global _store
    _store = _store or Store()
    rc = event.get("requestContext", {})
    route, conn = rc.get("routeKey"), rc.get("connectionId")
    if route == "$connect":
        q = event.get("queryStringParameters") or {}
        eid, who = q.get("event", ""), identify(q.get("token"), _store)
        if not who or not eid:
            return {"statusCode": 401}
        try:
            meta = _store.meta(eid)
        except NotFound:
            return {"statusCode": 404}
        allowed = (who["kind"] == "sandbox" and who["event"] == eid) or \
                  (who["kind"] == "planner" and meta.get("owner") == who["principal"] and not meta.get("sandbox"))
        if not allowed:
            return {"statusCode": 403}
        _store.add_conn(eid, conn)
        return {"statusCode": 200}
    if route == "$disconnect":
        _store.remove_conn(conn)
        return {"statusCode": 200}
    return {"statusCode": 200, "body": '{"type":"pong"}'}
