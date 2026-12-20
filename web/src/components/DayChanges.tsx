// "Something changed": the wedding day's surprises (a heater fails, a family turns up, a table can't be used), each
// re-seated with the fewest moves. On AWS the change travels DynamoDB stream -> EventBridge Pipe -> bus -> SQS ->
// Lambda -> Step Functions; locally it's one request. The new plan is shown on the map until the planner keeps it.
import { useMemo, useRef, useState } from "react";
import { backend, NotAvailable, type Action, type ChangeResult } from "../lib/backend";
import { SolverUnavailable } from "../lib/api";
import type { Guest, Instance, SolverEvent } from "../lib/types";

type Kind = "heater" | "family" | "declined" | "table";

export interface Proposal extends ChangeResult { trigger: string }

interface Props {
  instance: Instance;
  seats: Map<string, string>;
  onPreview: (p: Proposal | null) => void;
  onKeep: (p: Proposal) => void;
  onClose: () => void;
}

const FAMILY = [
  { first: "Kamla", age: 82 }, { first: "Suresh", age: 56 }, { first: "Anita", age: 52 },
  { first: "Rohan", age: 27 }, { first: "Priya", age: 24 }, { first: "Aarav", age: 6 },
];

/** An unannounced family: always with a grandparent over 80, who must be seated warm. */
function family(inst: Instance, size: number): Guest[] {
  const n = inst.guests.filter((g) => g.id.startsWith("late")).length;
  const hh = `late-family-${n + 1}`;
  return FAMILY.slice(0, size).map((f, i) => ({
    id: `late${n + i + 1}`, name: `${f.first} Malhotra`, side: "both", household: hh, age: f.age, flags: [],
    diet: null, languages: [], rsvp: "confirmed", plus_one_of: null, pinned_zone: null, tags: ["late arrival"], notes: "",
  }));
}

export default function DayChanges({ instance, seats, onPreview, onKeep, onClose }: Props) {
  const heaters = instance.venue.heaters.filter((h) => h.status === "on");
  const declined = useMemo(() => instance.guests.filter((g) => g.rsvp === "declined"), [instance]);
  const used = useMemo(() => {
    const n = new Map<string, number>();
    for (const z of seats.values()) n.set(z, (n.get(z) ?? 0) + 1);
    return n;
  }, [seats]);
  const tables = instance.venue.zones.filter((z) => z.status === "active");
  const [kind, setKind] = useState<Kind>(heaters.length ? "heater" : "family");
  const [heater, setHeater] = useState(heaters[0]?.id ?? "");
  const [size, setSize] = useState(4);
  const [late, setLate] = useState(Math.min(3, declined.length));
  const [table, setTable] = useState(tables[0]?.id ?? "");
  const [status, setStatus] = useState("");
  const [count, setCount] = useState(0);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Proposal | null>(null);
  const abort = useRef<AbortController | null>(null);
  const zoneName = (id: string) => instance.venue.zones.find((z) => z.id === id)?.name ?? id;

  const request = (): { actions: Action[]; trigger: string } | null => {
    switch (kind) {
      case "heater":
        return heater ? { actions: [{ type: "set_heater", heater, status: "failed" }], trigger: `heater ${heater} failed` } : null;
      case "family":
        return { actions: [{ type: "add_guests", guests: family(instance, size) }],
                 trigger: `a family of ${size} arrived unannounced` };
      case "declined": {
        const ids = declined.slice(0, late).map((g) => g.id);
        return ids.length ? { actions: [{ type: "set_rsvp", guests: ids, rsvp: "confirmed" }],
                              trigger: `${ids.length} guest${ids.length === 1 ? "" : "s"} who declined came after all` } : null;
      }
      case "table":
        return table ? { actions: [{ type: "set_zone", zone: table, status: "unavailable" }],
                         trigger: `${zoneName(table)} can't be used` } : null;
    }
  };

  const run = async () => {
    const req = request();
    if (!req) return;
    setError(""); setResult(null); setCount(0); onPreview(null);
    const ctl = new AbortController();
    abort.current = ctl;
    try {
      const events: SolverEvent[] = [];
      const res = await backend().change({ instance, assignment: Object.fromEntries(seats), ...req },
        (batch) => { events.push(...batch); setCount(events.length); }, setStatus, ctl.signal);
      if (res.status !== "feasible" && res.status !== "optimal") {
        setError(res.summary || "No plan keeps every rule after this change. Undo it, or change the venue.");
        return;
      }
      const p = { ...res, trigger: req.trigger };
      setResult(p);
      onPreview(p);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError(e instanceof NotAvailable ? e.message
        : e instanceof SolverUnavailable ? "The solver isn't reachable. Start it, or try again in a minute."
        : (e as Error).message);
    } finally {
      setStatus("");
      abort.current = null;
    }
  };

  const busy = status !== "";
  const close = () => { abort.current?.abort(); onPreview(null); onClose(); };

  return (
    <section className="day-panel" aria-label="Something changed">
      <header className="day-head">
        <h2>Something changed</h2>
        <button className="btn quiet sm" onClick={close}>Close</button>
      </header>

      {!result && (
        <>
          <p className="day-intro">Tell the planner what happened. It re-seats with as few moves as it can, and you see who moves before anything changes.</p>
          <fieldset className="day-kinds" disabled={busy}>
            <legend className="sr-only">What happened</legend>
            <label className={`day-kind${kind === "heater" ? " on" : ""}`}>
              <input type="radio" name="kind" checked={kind === "heater"} onChange={() => setKind("heater")} disabled={!heaters.length} />
              <span>A heater stopped working</span>
              {kind === "heater" && (
                <select value={heater} onChange={(e) => setHeater(e.target.value)} aria-label="Which heater">
                  {heaters.map((h) => <option key={h.id} value={h.id}>Heater {h.id}</option>)}
                </select>
              )}
            </label>
            <label className={`day-kind${kind === "family" ? " on" : ""}`}>
              <input type="radio" name="kind" checked={kind === "family"} onChange={() => setKind("family")} />
              <span>A family arrived unannounced, with a grandmother of 82</span>
              {kind === "family" && (
                <select value={size} onChange={(e) => setSize(+e.target.value)} aria-label="How many people">
                  {[2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} people</option>)}
                </select>
              )}
            </label>
            <label className={`day-kind${kind === "declined" ? " on" : ""}`}>
              <input type="radio" name="kind" checked={kind === "declined"} onChange={() => setKind("declined")} disabled={!declined.length} />
              <span>{declined.length ? "Guests who declined came after all" : "Guests who declined came after all (nobody declined)"}</span>
              {kind === "declined" && (
                <select value={late} onChange={(e) => setLate(+e.target.value)} aria-label="How many">
                  {declined.map((_, i) => <option key={i} value={i + 1}>{i + 1} of {declined.length}</option>)}
                </select>
              )}
            </label>
            <label className={`day-kind${kind === "table" ? " on" : ""}`}>
              <input type="radio" name="kind" checked={kind === "table"} onChange={() => setKind("table")} />
              <span>A table can't be used</span>
              {kind === "table" && (
                <select value={table} onChange={(e) => setTable(e.target.value)} aria-label="Which table">
                  {tables.map((z) => <option key={z.id} value={z.id}>{z.name || z.id} ({used.get(z.id) ?? 0} seated)</option>)}
                </select>
              )}
            </label>
          </fieldset>
          <div className="day-actions">
            {busy ? (
              <>
                <span className="day-status" role="status">{status}{count ? `, ${count} decisions` : ""}…</span>
                <button className="btn sm" onClick={() => abort.current?.abort()}>Stop</button>
              </>
            ) : (
              <button className="btn primary" onClick={run}>Re-seat with fewest moves</button>
            )}
          </div>
          {error && <p className="day-error" role="alert">{error}</p>}
        </>
      )}

      {result && (
        <>
          <p className="day-trigger">{result.trigger[0].toUpperCase() + result.trigger.slice(1)}.</p>
          <p className="day-summary">{result.summary || `${result.moved.length} guests moved.`}</p>
          {result.moved.length > 0 && (
            <ul className="day-moved">
              {result.moved.slice(0, 8).map((m) => (
                <li key={m.guest}><b>{m.name}</b> <span>{zoneName(m.from_zone)} → {zoneName(m.to_zone)}</span></li>
              ))}
              {result.moved.length > 8 && <li className="more">and {result.moved.length - 8} more</li>}
            </ul>
          )}
          <p className="day-note">The map shows the new plan. Nothing is saved until you keep it.</p>
          <div className="day-actions">
            <button className="btn" onClick={() => { setResult(null); onPreview(null); }}>Undo the change</button>
            <button className="btn primary" onClick={() => onKeep(result)}>Keep the new plan</button>
          </div>
        </>
      )}
    </section>
  );
}
