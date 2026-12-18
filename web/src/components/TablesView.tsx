import { needMark, tables, type Model } from "../lib/plan";

interface Props {
  model: Model;
  seats: Map<string, string>;
  highlight: Set<string> | null;
  selectedTable: string | null;
  onTable: (id: string) => void;
  onGuest: (id: string) => void;
}

/** Every table in one list: warmth, seats (a baby on a lap is not a seat), and who sits there. */
export default function TablesView({ model, seats, highlight, selectedTable, onTable, onGuest }: Props) {
  const list = tables(model, seats);
  return (
    <div className="tables-view">
      <table>
        <thead>
          <tr><th scope="col">Table</th><th scope="col">Warmth</th><th scope="col">Seats</th><th scope="col">Guests</th></tr>
        </thead>
        <tbody>
          {list.map(({ zone, guests }) => {
            const w = Math.max(0, Math.min(3, model.warmth[zone.id] ?? 0));
            const sitting = guests.filter((g) => !g.flags.includes("infant")).length;
            const babies = guests.length - sitting;
            return (
              <tr key={zone.id} className={selectedTable === zone.id ? "selected" : undefined}>
                <th scope="row"><button className="tlink" onClick={() => onTable(zone.id)}>{zone.name}</button></th>
                <td><span className={`wchip w${w}`}>{w} of 3</span></td>
                <td className="num">{sitting}/{zone.capacity}{babies ? ` + ${babies === 1 ? "baby" : `${babies} babies`}` : ""}</td>
                <td className="names">
                  {guests.length === 0 && <span className="spare-note">Spare table, from the extra seats the layout keeps</span>}
                  {guests.map((g, i) => {
                    const t = model.tierOf.get(g.id) ?? 3;
                    const need = needMark(g, t);
                    return (
                      <span key={g.id}>
                        <button className={`name-link${t < 3 ? " needs" : ""}${highlight?.has(g.id) ? " hit" : ""}`} onClick={() => onGuest(g.id)}>
                          {t < 3 && <span className={`glyph t${t}`} aria-hidden />}{g.name}{need ? <span className="need"> {need}</span> : null}
                        </button>{i < guests.length - 1 ? ", " : ""}
                      </span>
                    );
                  })}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
