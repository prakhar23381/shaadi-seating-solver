"""Decision events: one schema for everything the live decision view shows.

Messages are written from templates by the code that makes the decision; no model writes them. Timestamps are
telemetry only and never part of any hash.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Iterable, Literal

from pydantic import BaseModel, Field

Phase = Literal["LAYOUT", "PRE", "WARMTH", "STAGE", "MOVE", "LNS", "DIAG", "VERIFY", "AWS", "RUN"]


class Event(BaseModel):
    run_id: str
    seq: int
    ts: float
    phase: Phase
    kind: str
    guests: list[str] = Field(default_factory=list)
    zones: list[str] = Field(default_factory=list)
    delta: dict[str, int] = Field(default_factory=dict)
    message: str
    moves: dict[str, str] = Field(default_factory=dict)   # guest -> new zone (diffs only; the first plan has all)
    source: str = ""          # which process emitted it (e.g. "prepare", "seed-2", "pick"); events from parallel
                              # Lambdas are merged by (ts, source, seq)


Sink = Callable[[Event], None]


class JsonlSink:
    """Appends one JSON line per event and flushes, so a crash never loses earlier events."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8")

    def __call__(self, e: Event) -> None:
        self._fh.write(e.model_dump_json() + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


class EventLog:
    def __init__(self, run_id: str, sinks: Iterable[Sink] = (), clock: Callable[[], float] = time.time,
                 source: str = ""):
        self.run_id = run_id
        self.source = source
        self.sinks = list(sinks)
        self.events: list[Event] = []
        self._clock = clock

    def emit(self, phase: Phase, kind: str, message: str, *, guests: Iterable[str] = (), zones: Iterable[str] = (),
             delta: dict[str, int] | None = None, moves: dict[str, str] | None = None) -> Event:
        e = Event(run_id=self.run_id, seq=len(self.events) + 1, ts=self._clock(), phase=phase, kind=kind,
                  guests=list(guests), zones=list(zones), delta=dict(delta or {}), message=message,
                  source=self.source, moves=dict(moves or {}))
        self.events.append(e)
        for s in self.sinks:
            s(e)
        return e

    def of(self, phase: str) -> list[Event]:
        return [e for e in self.events if e.phase == phase]


def read_jsonl(path: str | Path) -> list[Event]:
    return [Event.model_validate(json.loads(line)) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]
