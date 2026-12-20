// Place cards with a "find my seat" QR code for every guest, ready to print and cut.
import { useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import { backend, NotAvailable } from "../lib/backend";
import type { Model } from "../lib/plan";
import type { SeatPlan } from "../lib/seat";

export default function QrSheet({ model, seats, onClose }: { model: Model; seats: Map<string, string>; onClose: () => void }) {
  const [codes, setCodes] = useState<Map<string, { url: string; svg: string }> | null>(null);
  const [chairs, setChairs] = useState<SeatPlan | undefined>();
  const [error, setError] = useState("");
  const zone = useMemo(() => new Map(model.instance.venue.zones.map((z) => [z.id, z.name || z.id])), [model]);
  const guests = useMemo(() => model.attending
    .filter((g) => seats.has(g.id) && !g.flags.includes("infant"))
    .sort((a, b) => (zone.get(seats.get(a.id)!) ?? "").localeCompare(zone.get(seats.get(b.id)!) ?? "", undefined, { numeric: true })
      || a.name.localeCompare(b.name)), [model, seats, zone]);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const assignment = Object.fromEntries(seats);
        const sp = await backend().seats(model.instance, assignment).catch(() => undefined);
        const links = await backend().seatLinks(model.instance, assignment, sp);
        const out = new Map<string, { url: string; svg: string }>();
        for (const g of guests) {
          const url = links[g.id];
          if (url) out.set(g.id, { url, svg: await QRCode.toString(url, { type: "svg", margin: 0, errorCorrectionLevel: "M" }) });
        }
        if (live) { setChairs(sp); setCodes(out); }
      } catch (e) {
        if (live) setError(e instanceof NotAvailable ? e.message : (e as Error).message);
      }
    })();
    return () => { live = false; };
  }, [model, seats, guests]);

  return (
    <div className="qr-sheet" role="dialog" aria-label="Find-my-seat cards">
      <header className="qr-head">
        <div>
          <h2>Find-my-seat cards</h2>
          <p>Each guest scans their code and sees their table and chair on a floor plan. If you re-seat on the day, the codes show the new table.</p>
        </div>
        <div className="qr-actions">
          <button className="btn" onClick={onClose}>Close</button>
          <button className="btn primary" onClick={() => window.print()} disabled={!codes}>Print the cards</button>
        </div>
      </header>
      {error && <p className="day-error" role="alert">{error}</p>}
      {!codes && !error && <p className="qr-wait" role="status">Making {guests.length} codes…</p>}
      {codes && (
        <ul className="qr-grid">
          {guests.map((g) => {
            const c = codes.get(g.id);
            return c ? (
              <li key={g.id} className="qr-card">
                <a href={c.url} target="_blank" rel="noreferrer" className="qr-code" aria-label={`Seat link for ${g.name}`}
                   dangerouslySetInnerHTML={{ __html: c.svg }} />
                <b>{g.name}</b>
                <span>{zone.get(seats.get(g.id)!)}{chairs?.tables[seats.get(g.id)!]?.seat[g.id] ? `, seat ${chairs.tables[seats.get(g.id)!].seat[g.id]}` : ""}</span>
              </li>
            ) : null;
          })}
        </ul>
      )}
    </div>
  );
}
