import { useId, useState } from "react";
import { needMark, tableName, type Model } from "../lib/plan";

interface Props {
  model: Model;
  seats: Map<string, string>;
  query: string;
  onQuery: (q: string) => void;
  onSelect: (id: string) => void;
}

/** Find a guest from the top bar; matches light up on the map and list here. */
export default function GuestSearch({ model, seats, query, onQuery, onSelect }: Props) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const q = query.trim().toLowerCase();
  const hits = q ? model.attending.filter((g) => g.name.toLowerCase().includes(q)) : [];
  const pick = (gid: string) => { onSelect(gid); setOpen(false); };

  return (
    <div className="find" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOpen(false); }}>
      <input type="search" placeholder="Find a guest" value={query} aria-label="Find a guest"
             aria-controls={id} aria-expanded={open && !!q}
             onFocus={() => setOpen(true)}
             onChange={(e) => { onQuery(e.target.value); setOpen(true); }}
             onKeyDown={(e) => {
               if (e.key === "Enter" && hits[0]) pick(hits[0].id);
               if (e.key === "Escape") { onQuery(""); setOpen(false); }
             }} />
      {open && q && (
        <ul className="find-list" id={id}>
          {hits.slice(0, 12).map((g) => {
            const t = model.tierOf.get(g.id) ?? 3;
            const need = needMark(g, t);
            return (
              <li key={g.id}>
                <button onClick={() => pick(g.id)}>
                  <span className={`glyph t${t}`} aria-hidden />
                  <span className="name">{g.name}</span>
                  {need && <span className="need">{need}</span>}
                  <span className="where">{tableName(model, seats.get(g.id))}</span>
                </button>
              </li>
            );
          })}
          {hits.length > 12 && <li className="more">{hits.length - 12} more on the map</li>}
          {hits.length === 0 && <li className="more">No guest named "{query}".</li>}
        </ul>
      )}
    </div>
  );
}
