"""Turn an instance into what the solver needs, and refuse to solve what can't be solved.

1. Canonical order.  2. Drop relations that can't apply (unknown, self, declined guests) with a warning.
3. Cores: people who must sit together (union-find over must_together).  4. Need tiers and zone warmth.
5. Contradictions found before solving (errors) and risks (warnings).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from .canonical import canonicalize
from .events import EventLog
from .model import Guest, Instance, Relation, Zone
from .rules import half_seats, is_critical, tier
from .warmth import failed_heater_impact, zone_warmth


class Issue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    guests: list[str] = Field(default_factory=list)
    zones: list[str] = Field(default_factory=list)
    row: int | None = None


@dataclass(frozen=True)
class Core:
    id: str
    members: tuple[str, ...]
    half_seats: int
    tier_counts: tuple[int, int, int]        # people in tier 1, 2, 3
    wheelchair: bool
    critical: bool
    pinned_zone: str | None


@dataclass
class Prepared:
    instance: Instance                       # canonical
    guests: dict[str, Guest]
    seated: list[str]                        # sorted ids
    relations: list[Relation]                # valid, among seated guests
    cores: list[Core]
    core_of: dict[str, str]
    tiers: dict[str, int]
    zones: dict[str, Zone]                   # active zones only
    warmth: dict[str, int]                   # every zone
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def warm(self, zone_id: str) -> bool:
        return self.warmth[zone_id] >= self.instance.settings.warm_threshold


class _UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            lo, hi = sorted((ra, rb))                 # deterministic root: smallest id
            self.parent[hi] = lo


def _names(guests: dict[str, Guest], ids) -> str:
    return ", ".join(guests[i].name for i in ids)



def _need(c) -> str:
    return "needs" if len(c.members) == 1 else "need"


def _room(c, guests) -> str:
    """'room for 1 wheelchair user' / 'room for 3 people, 1 in a wheelchair' (not '1.5 seats')."""
    wc = sum(1 for g in c.members if guests[g].has("wheelchair"))
    n = len(c.members)
    if wc == n:
        return f"room for {n} wheelchair user{'s' if n != 1 else ''}"
    if wc:
        return f"room for {n} people, {wc} in a wheelchair"
    return f"room for {n} {'person' if n == 1 else 'people'}"

def prepare(inst: Instance, log: EventLog | None = None) -> Prepared:
    inst = canonicalize(inst)
    s = inst.settings
    issues: list[Issue] = []

    def issue(sev, code, msg, guests=(), zones=()):
        it = Issue(severity=sev, code=code, message=msg, guests=list(guests), zones=list(zones))
        issues.append(it)
        if log is not None and sev == "error":
            log.emit("PRE", f"contradiction.{code.lower()}", f"⚠ {msg}", guests=guests, zones=zones)

    # --- guests -------------------------------------------------------------------------------------------------
    guests: dict[str, Guest] = {}
    for g in inst.guests:
        if g.id in guests:
            issue("error", "DUPLICATE_ID", f"Guest id {g.id} is used twice ({guests[g.id].name}, {g.name}).", [g.id])
            continue
        guests[g.id] = g
    seated = sorted(i for i, g in guests.items() if g.seated)
    seated_set = set(seated)
    for g in guests.values():
        if g.plus_one_of and g.plus_one_of not in guests:
            issue("warning", "PLUS_ONE_UNKNOWN", f"{g.name} is a plus-one of '{g.plus_one_of}', who isn't on the list.",
                  [g.id])

    # --- relations ----------------------------------------------------------------------------------------------
    relations: list[Relation] = []
    for r in inst.relations:
        missing = [x for x in (r.a, r.b) if x not in guests]
        if missing:
            issue("warning", "REL_UNKNOWN_GUEST", f"A '{r.kind}' rule mentions someone not on the list ({', '.join(missing)}); ignored.",
                  [x for x in (r.a, r.b) if x in guests])
            continue
        if r.a == r.b:
            issue("warning", "REL_SELF", f"A '{r.kind}' rule pairs {guests[r.a].name} with themselves; ignored.", [r.a])
            continue
        if r.a not in seated_set or r.b not in seated_set:
            continue                                   # a declined guest: the rule simply doesn't apply
        relations.append(r)

    # --- cores --------------------------------------------------------------------------------------------------
    uf = _UnionFind(seated)
    for r in relations:
        if r.kind == "must_together":
            uf.union(r.a, r.b)
    members_of: dict[str, list[str]] = defaultdict(list)
    for gid in seated:
        members_of[uf.find(gid)].append(gid)

    tiers = {gid: tier(guests[gid], s) for gid in seated}
    zones_all = {z.id: z for z in inst.venue.zones}
    active = {zid: z for zid, z in zones_all.items() if z.status == "active"}
    warmth = zone_warmth(inst.venue)
    warm_ids = {zid for zid in active if warmth[zid] >= s.warm_threshold}

    cores: list[Core] = []
    core_of: dict[str, str] = {}
    for root in sorted(members_of):
        mem = tuple(sorted(members_of[root]))
        tc = [0, 0, 0]
        for m in mem:
            tc[tiers[m] - 1] += 1
        pins = sorted({guests[m].pinned_zone for m in mem if guests[m].pinned_zone})
        cid = f"c:{mem[0]}"
        if len(pins) > 1:
            issue("error", "PIN_SPLIT_CORE", f"{_names(guests, mem)} must sit together but are pinned to different zones "
                  f"({', '.join(pins)}).", mem, pins)
        core = Core(id=cid, members=mem, half_seats=sum(half_seats(guests[m], s) for m in mem), tier_counts=tuple(tc),
                    wheelchair=any(guests[m].has("wheelchair") for m in mem),
                    critical=any(is_critical(guests[m], s) for m in mem), pinned_zone=pins[0] if pins else None)
        cores.append(core)
        for m in mem:
            core_of[m] = cid
        if len(mem) > 1 and log is not None:
            log.emit("PRE", "core.formed", f"{_names(guests, mem)} form one block ({len(mem)} people): they must sit "
                     f"together.", guests=mem)

    # --- contradictions -------------------------------------------------------------------------------------------
    for r in relations:
        if r.kind == "keep_apart" and core_of[r.a] == core_of[r.b]:
            issue("error", "KEEP_APART_IN_CORE", f"{guests[r.a].name} and {guests[r.b].name} must sit together (through "
                  f"other must-together rules) but are also to be kept apart.", [r.a, r.b])
        if r.kind == "keep_apart":
            pa, pb = guests[r.a].pinned_zone, guests[r.b].pinned_zone
            if pa and pa == pb:
                issue("error", "PIN_KEEP_APART", f"{guests[r.a].name} and {guests[r.b].name} are to be kept apart but are "
                      f"both pinned to {pa}.", [r.a, r.b], [pa])

    max_cap = max((2 * z.capacity for z in active.values()), default=0)
    for c in cores:
        if c.half_seats > max_cap:
            issue("error", "CORE_TOO_BIG", f"{_names(guests, c.members)} must sit together but need {c.half_seats / 2:g} "
                  f"seats; the biggest zone has {max_cap / 2:g}.", c.members)
        if c.wheelchair and not any(z.accessible and 2 * z.capacity >= c.half_seats for z in active.values()):
            issue("error", "NO_ACCESSIBLE_ZONE", f"{_names(guests, c.members)} {_need(c)} an accessible zone with "
                  f"{_room(c, guests)}; there is none.", c.members)
        if c.pinned_zone:
            z = zones_all.get(c.pinned_zone)
            if z is None or z.status != "active":
                issue("error", "PIN_BAD_ZONE", f"{_names(guests, c.members)} pinned to {c.pinned_zone}, which "
                      f"{'does not exist' if z is None else 'is unavailable'}.", c.members, [c.pinned_zone])
            else:
                if c.wheelchair and not z.accessible:
                    issue("error", "PIN_INACCESSIBLE", f"{_names(guests, c.members)} pinned to {z.id}, which is not "
                          f"wheelchair accessible.", c.members, [z.id])
                if c.critical and z.id not in warm_ids:
                    issue("error", "PIN_COLD_CRITICAL", f"{_names(guests, c.members)} pinned to {z.id}, which is cold, "
                          f"but includes someone who must be warm.", c.members, [z.id])

    # Every block needs at least one zone that satisfies all of its requirements at once.
    for c in cores:
        if c.pinned_zone or c.half_seats > max_cap:
            continue                                   # already reported above
        legal = [z for z in active.values() if 2 * z.capacity >= c.half_seats
                 and (not c.wheelchair or z.accessible) and (not c.critical or z.id in warm_ids)]
        if not legal and (c.wheelchair and c.critical):
            issue("error", "NO_WARM_ACCESSIBLE_ZONE", f"{_names(guests, c.members)} {_need(c)} a zone that is warm and "
                  f"wheelchair accessible with {_room(c, guests)}; there is none. Put a heater by an "
                  f"accessible zone.", c.members)
        elif not legal and c.critical and warm_ids:
            issue("error", "NO_WARM_ZONE_BIG_ENOUGH", f"{_names(guests, c.members)} must be warm and {_need(c)} "
                  f"{_room(c, guests)}; no warm zone is that big.", c.members)

    need = sum(c.half_seats for c in cores)
    have = sum(2 * z.capacity for z in active.values())
    if need > have:
        issue("error", "OVER_CAPACITY", f"{need / 2:g} seats needed but only {have / 2:g} available: add "
              f"{-(-(need - have) // 2)} more seats.")
    critical_need = sum(c.half_seats for c in cores if c.critical)
    warm_have = sum(2 * active[z].capacity for z in warm_ids)
    if critical_need and not warm_ids:
        issue("error", "NO_WARM_ZONE", "Some guests must be warm, but no zone is warm. Add or move a heater.")
    elif critical_need > warm_have:
        issue("warning", "WARM_SHORTAGE", f"Guests who must be warm need {critical_need / 2:g} seats with their blocks; "
              f"warm zones have {warm_have / 2:g}. Likely impossible.")

    # --- events -------------------------------------------------------------------------------------------------
    if log is not None:
        tc = [sum(1 for t in tiers.values() if t == k) for k in (1, 2, 3)]
        log.emit("PRE", "tiers", f"Need tiers: {tc[0]} tier-1 (80+, health, infants, pregnant), {tc[1]} tier-2, "
                 f"{tc[2]} tier-3.", delta={"tier1": tc[0], "tier2": tc[1], "tier3": tc[2]})
        for hid, hit in failed_heater_impact(inst.venue).items():
            if hit:
                log.emit("WARMTH", "heater.failed", f"Heater {hid} failed: " + ", ".join(
                    f"{zid} {a}→{b}" for zid, a, b in hit) + ".", zones=[zid for zid, _, _ in hit])
        log.emit("WARMTH", "summary", f"{len(warm_ids)} of {len(active)} zones are warm ({warm_have / 2:g} seats).",
                 zones=sorted(warm_ids), delta={"warm_zones": len(warm_ids), "warm_seats_x2": warm_have})

    return Prepared(instance=inst, guests=guests, seated=seated, relations=relations, cores=cores, core_of=core_of,
                    tiers=tiers, zones=active, warmth=warmth, issues=issues)
