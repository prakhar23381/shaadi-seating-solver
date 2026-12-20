import {
  badges, explainGuest, goals, householdsAt, needMark, seatNumbers, tableLead, tableName, tables, whyNot, type Model,
} from "../lib/plan";
import type { SeatPlan } from "../lib/seat";
import type { SolverEvent } from "../lib/types";
import type { Selection } from "./Planner";
import { Badge, Badges, Card, Info, Stat, Tip, type Tone } from "./ui";
import WhyNot from "./WhyNot";

interface Props {
  model: Model;
  seats: Map<string, string>;
  selection: Selection;
  onSelect: (s: Selection) => void;
  events: SolverEvent[];
  /** each guest's chair, from the seats-within-a-table solve (else chairs are numbered in list order) */
  chairs?: SeatPlan;
}

function chairNumbers(model: Model, seats: Map<string, string>, zoneId: string, chairs?: SeatPlan): Map<string, number> {
  const t = chairs?.tables[zoneId];
  return t ? new Map(Object.entries(t.seat)) : seatNumbers(model, seats, zoneId);
}

const SIDE_TAG: Record<string, string> = { bride: "Bride", groom: "Groom", both: "Both sides" };
const WARM_TIP = ["Out of every heater's reach", "At the edge of a heater's reach", "Within a heater's reach", "Right beside a heater"];

function WarmBadge({ w, extra }: { w: number; extra?: string }) {
  return <Badge tone={`w${w}` as Tone} tip={`${WARM_TIP[w]}${extra ?? ""}. Warmth 2 or more counts as warm.`}>Warmth {w}/3</Badge>;
}

export default function Inspector({ model, seats, selection, onSelect, events, chairs }: Props) {
  const back = <button className="back" onClick={() => onSelect(null)}>Whole plan</button>;

  if (selection?.kind === "guest") {
    const g = model.guests.get(selection.id);
    if (!g) return null;
    const t = model.tierOf.get(g.id) ?? 3;
    const z = seats.get(g.id);
    const reasons = explainGuest(model, g.id, seats);
    const mates = z ? tables(model, seats).find((x) => x.zone.id === z)?.guests.filter((o) => o.id !== g.id) ?? [] : [];
    const group = model.groupOf.get(g.id);
    const seat = z ? chairNumbers(model, seats, z, chairs).get(g.id) : undefined;
    const chairWhy = z ? chairs?.tables[z]?.why[g.id] ?? [] : [];
    const w = z ? Math.max(0, Math.min(3, model.warmth[z] ?? 0)) : 0;
    return (
      <section className="panel insp" aria-label={`About ${g.name}`}>
        {back}
        <h2>{g.name}</h2>
        <Badges>
          <Badge tone={g.side}>{SIDE_TAG[g.side]}</Badge>
          {group && <Badge>{group.label}</Badge>}
          {g.age != null && !badges(g, t).includes(String(g.age)) && <Badge>{g.age}</Badge>}
          {badges(g, t).map((b) => <Badge key={b} tone="strong" icon={<span className={`glyph t${g.flags.includes("infant") ? "baby" : t}`} />}>{b}</Badge>)}
        </Badges>
        {z ? (
          <Card className="seat-card">
            <button className="tlink big" onClick={() => onSelect({ kind: "table", id: z })}>{tableName(model, z)}</button>
            <Badges>
              {seat ? <Badge>Seat {seat}</Badge> : g.flags.includes("infant") ? <Badge>On a lap</Badge> : null}
              <WarmBadge w={w} />
            </Badges>
          </Card>
        ) : <Card className="seat-card"><Badge tone="unmet">Not seated yet</Badge></Card>}
        <h3>Why here</h3>
        <Badges>
          {reasons.map((r, i) => (
            <Badge key={i} tone={r.ok === true ? "met" : r.ok === false ? "unmet" : "neutral"} tip={r.text}
                   icon={r.ok === true ? "✓" : r.ok === false ? "!" : undefined}>{r.short}</Badge>
          ))}
        </Badges>
        {chairWhy.length > 0 && (
          <>
            <h3>Why this chair<Info tip="Once everyone has a table, each table's chairs are solved too: need first (wheelchair space, couples side by side), then friends, then the view of the stage." /></h3>
            <ul className="chair-why">{chairWhy.map((w) => <li key={w}>{w[0].toUpperCase() + w.slice(1)}</li>)}</ul>
          </>
        )}
        {mates.length > 0 && (
          <>
            <h3>At the table</h3>
            <div className="chips">
              {mates.map((o) => {
                const ot = model.tierOf.get(o.id) ?? 3;
                const known = o.household && o.household === g.household ? "Same household"
                  : (model.links.get(g.id) ?? []).some((l) => l.other === o.id && (l.kind === "must_together" || l.weight > 0)) ? "Knows them well" : null;
                return (
                  <Tip key={o.id} tip={`${o.name}${needMark(o, ot) ? `, ${needMark(o, ot)}` : ""}${known ? `. ${known}.` : ""}`}>
                    <button className={`chip${known ? " known" : ""}`} onClick={() => onSelect({ kind: "guest", id: o.id })}>
                      <span className={`glyph t${o.flags.includes("infant") ? "baby" : ot}`} aria-hidden />{o.name.split(" ")[0]}
                    </button>
                  </Tip>
                );
              })}
            </div>
          </>
        )}
        <WhyNot key={g.id} model={model} seats={seats} guest={g.id} />
      </section>
    );
  }

  if (selection?.kind === "table") {
    const s = tables(model, seats).find((x) => x.zone.id === selection.id);
    if (!s) return null;
    const { zone } = s;
    const w = Math.max(0, Math.min(3, model.warmth[zone.id] ?? 0));
    const sitting = s.guests.filter((g) => !g.flags.includes("infant")).length;
    const babies = s.guests.length - sitting;
    const heaters = model.instance.venue.heaters.filter((h) => h.status === "on")
      .map((h) => ({ id: h.id, d: Math.hypot(h.x - zone.x, h.y - zone.y) / 10 }))
      .sort((a, b) => a.d - b.d);
    const near = heaters[0] && heaters[0].d <= 6.5 ? heaters[0] : null;
    const seatNo = chairNumbers(model, seats, zone.id, chairs);
    const groups = householdsAt(model, seats, zone.id);
    const why = whyNot(model, seats, zone.id);
    const lead = tableLead(model, seats, zone.id);
    return (
      <section className="panel insp" aria-label={zone.name}>
        {back}
        <h2>{zone.name}</h2>
        <Badges>
          <WarmBadge w={w} extra={near ? `, ${near.d.toFixed(1)} m from heater ${near.id}` : ""} />
          <Badge tip={`${sitting} of ${zone.capacity} chairs taken`}>{sitting}/{zone.capacity} seats</Badge>
          {babies > 0 && <Badge tip="Babies sit on a lap, not a chair">+{babies} {babies === 1 ? "baby" : "babies"}</Badge>}
          {s.needWarmth > 0 && <Badge tone={s.warm ? "met" : "unmet"} tip={lead}>{s.needWarmth} need warmth</Badge>}
          {s.guests.length === 0 && <Badge tip={lead}>Spare</Badge>}
          {zone.accessible && <Badge tip="Near a clear, step-free path">Step-free</Badge>}
          {zone.indoor && <Badge tip="Inside a covered hall: always warm">Indoors</Badge>}
        </Badges>
        {groups.map((h) => (
          <div className="hh" key={h.key}>
            <div className="hh-name">
              <span className="hh-label">{h.label}</span>
              <Badge tone={h.side}>{SIDE_TAG[h.side]}</Badge>
              {h.ties.map((x, i) => <Badge key={i} tone={x.apart ? "unmet" : "neutral"} tip={x.text}>{x.short}</Badge>)}
            </div>
            {h.guests.map((g) => {
              const t = model.tierOf.get(g.id) ?? 3;
              const need = needMark(g, t);
              const n = seatNo.get(g.id);
              return (
                <button className="person" key={g.id} onClick={() => onSelect({ kind: "guest", id: g.id })}>
                  <span className={`glyph t${g.flags.includes("infant") ? "baby" : t}`} aria-hidden />
                  <span className="who">{g.name}</span>
                  <span>{need && <span className={`badge ${t < 3 ? "strong" : "neutral"}`}>{need}</span>}</span>
                  <span className="seat" title={n ? `Seat ${n}` : "On a lap"}>{n ?? "lap"}</span>
                </button>
              );
            })}
          </div>
        ))}
        {why.length > 0 && (
          <>
            <h3>{s.warm || s.needWarmth ? "Other warm tables" : "Why not a warm table"}
              <Info tip="Why these guests got this table and not another warm one." /></h3>
            <div className="cards">
              {why.map((x, i) => x.kind === "warm" ? (
                <Card key={i} className="mini" tip={`${x.name}: ${x.free ? `${x.free} free seats` : "full"}, and ${x.need} of its ${x.guests} guests need warmth.`}>
                  <button className="tlink" onClick={() => onSelect({ kind: "table", id: x.id })}>{x.name}</button>
                  <Badges>
                    <Badge tone={x.free ? "neutral" : "strong"}>{x.free ? `${x.free} free` : "Full"}</Badge>
                    <Badge tone="met">{x.need}/{x.guests} in need</Badge>
                  </Badges>
                </Card>
              ) : x.kind === "tepid" ? (
                <Card key={i} className="mini" tip={`Warmth 1 is below the ${x.threshold} that counts as warm, so nobody who needs warmth is seated there.`}>
                  <span className="mini-title">{x.ids.length > 1 ? "Tables" : "Table"} {x.names}</span>
                  <Badges><Badge tone="w1">Warmth 1/3</Badge><Badge>Too cold</Badge></Badges>
                </Card>
              ) : (
                <Card key={i} className="mini wide" tip={`The ${x.tables} warm tables hold ${x.used} of ${x.cap} seats: ${x.need} guests who need warmth and the families they came with.`}>
                  <span className="mini-title">{x.tables} warm tables</span>
                  <Badges><Badge tone="strong">{x.used}/{x.cap} taken</Badge><Badge tone="met">{x.need} in need</Badge></Badges>
                </Card>
              ))}
            </div>
          </>
        )}
      </section>
    );
  }

  const gl = goals(model, seats);
  const warmZones = model.instance.venue.zones.filter((z) => model.warm(z.id));
  const warmSeats = warmZones.reduce((a, z) => a + z.capacity, 0);
  const verify = events.find((e) => e.phase === "VERIFY");
  const broken = verify?.message.match(/(\d+) violations?/)?.[1];
  const full = (p: [number, number]) => (p[0] === p[1] ? "met" : "unmet");
  return (
    <section className="panel insp" aria-label="The whole plan">
      <h2>The whole plan</h2>
      <Badges>
        <Badge tone="w2" tip="Tables with warmth 2 or more">{warmZones.length}/{model.instance.venue.zones.length} tables warm</Badge>
        <Badge tip="Chairs at warm tables">{warmSeats} warm seats</Badge>
        <Badge tip={`${gl.t3[0]} guests who don't need warmth got the warm seats left over`}>{gl.t3[0]} others warm</Badge>
      </Badges>
      <div className="stats">
        <Stat value={`${gl.t1[0]}/${gl.t1[1]}`} label="Most at risk, warm" tone={full(gl.t1)}
              tip="Guests 80 or over, unwell, pregnant, and babies: seated warm before anyone else." />
        <Stat value={`${gl.t2[0]}/${gl.t2[1]}`} label="65+ warm" tone={full(gl.t2)}
              tip="Guests over 65 or with a walking aid: seated warm next." />
        <Stat value={`${gl.known[0]}/${gl.known[1]}`} label="Know someone"
              tip="Guests who share a table with family or someone they know well (babies not counted)." />
        {broken != null && <Stat value={broken} label="Broken rules" tone={broken === "0" ? "met" : "unmet"}
                                 tip="An independent checker re-verifies every rule after the solver finishes." />}
      </div>
      <p className="hint">Select a table or a guest.</p>
    </section>
  );
}
