// "Why not at another table?": the solver moves the guest (with anyone who must sit with them) to the chosen table,
// re-seats just those two tables, and names the first thing that gets worse in priority order.
import { useState } from "react";
import { backend, NotAvailable, type WhyNot as Answer } from "../lib/backend";
import { SolverUnavailable } from "../lib/api";
import type { Model } from "../lib/plan";

export default function WhyNot({ model, seats, guest }: { model: Model; seats: Map<string, string>; guest: string }) {
  const here = seats.get(guest);
  const others = model.instance.venue.zones.filter((z) => z.status === "active" && z.id !== here);
  const [table, setTable] = useState(others[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ table: string; a: Answer } | null>(null);
  const [error, setError] = useState("");
  if (!here || !others.length) return null;
  const name = (id: string) => model.instance.venue.zones.find((z) => z.id === id)?.name || id;
  // the solver speaks in table ids; the planner sees table names
  const ids = new Set(model.instance.venue.zones.map((z) => z.id));
  const named = (text: string) => text.replace(/\b[\w-]+\b/g, (w) => (ids.has(w) ? name(w) : w));

  const ask = async () => {
    setBusy(true); setError(""); setAnswer(null);
    try {
      const a = await backend().whyNot(model.instance, Object.fromEntries(seats), guest, table);
      setAnswer({ table, a });
    } catch (e) {
      setError(e instanceof NotAvailable ? e.message
        : e instanceof SolverUnavailable ? "The solver isn't reachable. Try again in a minute."
        : (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="whynot">
      <h3>Why not another table?</h3>
      <div className="whynot-row">
        <select value={table} onChange={(e) => { setTable(e.target.value); setAnswer(null); }} aria-label="Which table">
          {others.map((z) => <option key={z.id} value={z.id}>{z.name || z.id}</option>)}
        </select>
        <button className="btn sm" onClick={ask} disabled={busy}>{busy ? "Trying it…" : "Ask"}</button>
      </div>
      {answer && (
        <p className={`whynot-answer${answer.a.possible && !answer.a.worse_term ? " free" : ""}`} role="status">
          {named(answer.a.summary || (answer.a.hard_reasons[0] ?? `Nothing stops a move to ${name(answer.table)}.`))}
        </p>
      )}
      {error && <p className="whynot-answer err" role="alert">{error}</p>}
    </div>
  );
}
