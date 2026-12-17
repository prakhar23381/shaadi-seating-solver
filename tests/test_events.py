from shaadi.actions import SetHeater, apply_actions
from shaadi.events import EventLog, JsonlSink, read_jsonl
from shaadi.generator import GenConfig, generate
from shaadi.preprocess import prepare


def test_preprocessing_writes_pre_and_warmth_events_to_jsonl(tmp_path):
    inst = generate(4, GenConfig(guests=200))
    heater = inst.venue.heaters[0].id
    inst, _ = apply_actions(inst, [SetHeater(heater=heater, status="failed")])
    path = tmp_path / "run.jsonl"
    sink = JsonlSink(path)
    log = EventLog("run-1", [sink])
    prepare(inst, log)
    sink.close()
    events = read_jsonl(path)
    assert events == log.events
    phases = {e.phase for e in events}
    assert {"PRE", "WARMTH"} <= phases
    failed = [e for e in events if e.kind == "heater.failed"]
    assert len(failed) == 1 and failed[0].message.startswith(f"Heater {heater} failed:") and failed[0].zones


def test_events_are_sequenced_and_clock_is_injectable():
    t = iter(range(100))
    log = EventLog("r", clock=lambda: float(next(t)))
    log.emit("RUN", "start", "Run started.")
    log.emit("STAGE", "lock", "Stage locked.", delta={"social": 5})
    assert [(e.seq, e.ts) for e in log.events] == [(1, 0.0), (2, 1.0)]
    assert log.of("STAGE")[0].delta == {"social": 5}
