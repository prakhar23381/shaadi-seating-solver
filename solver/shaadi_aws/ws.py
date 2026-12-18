"""Streaming decision events to browsers over API Gateway WebSocket, without ever slowing the solver.

`WsPoster` is an EventLog sink: `__call__` only puts the event on an in-memory queue. A background thread batches
events (a quarter second, or 40 events, or ~90 KB, whichever comes first) and posts each batch to every connection
watching the wedding. Connections that have gone away are dropped. `close()` flushes what is left.
"""
from __future__ import annotations

import json
import queue
import threading
import time

import boto3

_STOP = object()
MAX_BATCH = 40
MAX_BYTES = 90_000           # API Gateway WebSocket messages are capped at 128 KB


class WsPoster:
    def __init__(self, endpoint: str | None, connections: list[str], run_id: str, event_id: str,
                 on_gone=None, client=None, batch_s: float = 0.25):
        self.conns = list(connections)
        self.run_id, self.event_id = run_id, event_id
        self.on_gone = on_gone
        self.batch_s = batch_s
        self.sent = 0
        self.client = client or (boto3.client("apigatewaymanagementapi", endpoint_url=endpoint)
                                 if endpoint and connections else None)
        self.q: queue.Queue = queue.Queue()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    # sink interface ------------------------------------------------------------------------------------------
    def __call__(self, e) -> None:
        self.q.put(("event", e.model_dump()))

    def send(self, msg: dict) -> None:
        """Send a non-event message (run status, plan ready) in order with the events."""
        self.q.put(("raw", msg))

    def close(self, timeout: float = 15.0) -> None:
        self.q.put(_STOP)
        self._t.join(timeout)

    # background ------------------------------------------------------------------------------------------------
    def _loop(self) -> None:
        batch: list[dict] = []
        size = 0
        deadline = None
        while True:
            wait = None if deadline is None else max(0.0, deadline - time.monotonic())
            try:
                item = self.q.get(timeout=wait)
            except queue.Empty:
                item = None
            if item is _STOP:
                self._flush(batch)
                return
            if item is None:                               # batch window elapsed
                self._flush(batch)
                batch, size, deadline = [], 0, None
                continue
            kind, payload = item
            if kind == "raw":
                self._flush(batch)
                batch, size, deadline = [], 0, None
                self._post(payload)
                continue
            n = len(json.dumps(payload))
            if batch and (len(batch) >= MAX_BATCH or size + n > MAX_BYTES):
                self._flush(batch)
                batch, size = [], 0
            batch.append(payload)
            size += n
            if deadline is None:
                deadline = time.monotonic() + self.batch_s

    def _flush(self, batch: list[dict]) -> None:
        if batch:
            self._post({"type": "events", "event_id": self.event_id, "run_id": self.run_id, "events": batch})

    def _post(self, msg: dict) -> None:
        if self.client is None:
            return
        data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        for c in list(self.conns):
            try:
                self.client.post_to_connection(ConnectionId=c, Data=data)
                self.sent += 1
            except self.client.exceptions.GoneException:
                self.conns.remove(c)
                if self.on_gone:
                    try:
                        self.on_gone(c)
                    except Exception:            # a cleanup failure must never break a solve
                        pass
            except Exception:                    # network hiccup: drop this message for this browser only
                pass


class BufferSink:
    """Collects events in memory so a step can save them to S3 as JSONL when it finishes."""

    def __init__(self):
        self.events = []

    def __call__(self, e) -> None:
        self.events.append(e)

    def jsonl(self) -> str:
        return "".join(e.model_dump_json() + "\n" for e in self.events)
