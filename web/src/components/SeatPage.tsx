// What a guest sees on their phone after scanning their QR code: their table, and where it is from the gate.
import { useEffect, useMemo, useState } from "react";
import { API, deployed } from "../lib/api";
import { unpack, type SeatCard } from "../lib/seat";

export default function SeatPage({ token }: { token: string }) {
  // a packed link carries its card; a token is looked up on the server
  const local = useMemo((): { card?: SeatCard; error?: string } | null => {
    if (token.startsWith("~")) {
      try { return { card: unpack(token.slice(1)) }; } catch { return { error: "This link is damaged. Ask the hosts for your table." }; }
    }
    return deployed ? null : { error: "This link needs the live site." };
  }, [token]);
  const [fetched, setCard] = useState<SeatCard | null>(null);
  const [fetchError, setError] = useState("");
  const card = local ? local.card ?? null : fetched;
  const error = local ? local.error ?? "" : fetchError;

  useEffect(() => {
    if (local) return;
    let live = true;
    const load = () => fetch(`${API}/seat/${encodeURIComponent(token)}`)
      .then(async (r) => {
        if (r.status === 404) throw new Error("This link isn't valid any more. Ask the hosts for your table.");
        if (!r.ok) throw new Error("Couldn't load your seat. Check your connection and try again.");
        return r.json() as Promise<SeatCard>;
      })
      .then((c) => { if (live) { setCard(c); setError(""); } })
      .catch((e: Error) => { if (live) setError(e.message); });
    load();
    const id = setInterval(load, 60_000);          // seats can change on the day; keep the card current
    return () => { live = false; clearInterval(id); };
  }, [token, local]);

  if (error) return <main className="seat-page"><p className="seat-error" role="alert">{error}</p></main>;
  if (!card) return <main className="seat-page" aria-busy="true" />;

  const W = card.venue.width || Math.max(...card.tables.map((t) => t.x)) + 60;
  const D = card.venue.depth || Math.max(...card.tables.map((t) => t.y)) + 60;
  return (
    <main className="seat-page">
      <p className="seat-event">{card.event.replace("Demo wedding: ", "")}</p>
      <h1 className="seat-name">{card.name}</h1>
      {card.table ? (
        <>
          <p className="seat-label">Your table</p>
          <p className="seat-table">{card.table}</p>
          {card.seat ? <p className="seat-chair">Seat {card.seat}</p> : card.lap ? <p className="seat-chair">On a parent's lap</p> : null}
          <svg className="seat-map" viewBox={`-10 -10 ${W + 20} ${D + 20}`} role="img"
               aria-label={`Floor plan with ${card.table} marked`}>
            <rect x={0} y={0} width={W} height={D} rx={8} className="sm-room" />
            {card.landmarks.map((l, i) => l.w && l.h ? (
              <g key={i}>
                <rect x={l.x - l.w / 2} y={l.y - l.h / 2} width={l.w} height={l.h} rx={4} className={`sm-lm ${l.kind}`} />
                {(l.kind === "stage" || l.kind === "entrance") && (
                  <text x={l.x} y={l.kind === "entrance" ? l.y - l.h / 2 - 8 : l.y + 8} className="sm-text">{l.kind === "stage" ? "Stage" : l.name || "Gate"}</text>
                )}
              </g>
            ) : null)}
            {card.tables.map((t, i) => <circle key={i} cx={t.x} cy={t.y} r={t.w / 2} className="sm-table" />)}
            {card.table_at && (
              <g>
                <circle cx={card.table_at.x} cy={card.table_at.y} r={card.table_at.w / 2 + 14} className="sm-ring" />
                <circle cx={card.table_at.x} cy={card.table_at.y} r={card.table_at.w / 2 + 2} className="sm-you" />
              </g>
            )}
          </svg>
        </>
      ) : <p className="seat-label">Your table isn't set yet. Ask the hosts at the gate.</p>}
      {card.updated ? <p className="seat-updated">Updated {new Date(card.updated * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</p> : null}
    </main>
  );
}
