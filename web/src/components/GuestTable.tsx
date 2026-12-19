import { useState } from "react";
import { Badge, Badges } from "./ui";
import { badges } from "../lib/plan";
import type { Guest } from "../lib/types";

const SHOWN = 40;

/** The guest list as a compact table: who, which side, and what each guest needs. */
export default function GuestTable({ guests }: { guests: Guest[] }) {
  const [all, setAll] = useState(false);
  const rows = all ? guests : guests.slice(0, SHOWN);
  return (
    <div className="guest-table">
      <table>
        <thead>
          <tr><th>Name</th><th>Side</th><th>Household</th><th>Needs</th><th>Food</th><th aria-label="Has a note" /></tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.id} className={g.rsvp === "declined" ? "declined" : undefined}>
              <td>{g.name}{g.rsvp === "declined" && <span className="sr-only"> (not coming)</span>}</td>
              <td><Badge tone={g.side}>{g.side}</Badge></td>
              <td className="muted">{g.household ?? ""}</td>
              <td>
                <Badges>
                  {badges(g, 1).map((b) => <Badge key={b} tone="heat">{b}</Badge>)}
                  {g.flags.includes("vip") && <Badge tone="strong">VIP</Badge>}
                  {g.rsvp === "maybe" && <Badge>Maybe</Badge>}
                  {g.rsvp === "declined" && <Badge tone="unmet">Not coming</Badge>}
                </Badges>
              </td>
              <td className="muted">{g.diet ?? ""}</td>
              <td>{g.notes && <Badge tip={g.notes}>Note</Badge>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {guests.length > SHOWN && (
        <button className="btn" onClick={() => setAll((v) => !v)}>
          {all ? `Show the first ${SHOWN}` : `Show all ${guests.length} guests`}
        </button>
      )}
    </div>
  );
}
