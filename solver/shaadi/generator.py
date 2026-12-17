"""Seeded synthetic Indian weddings: family trees, friend groups, random (often messy) preferences, feuds, a venue
with heaters and wind. The same seed and settings always give the same wedding.

Uses Python's `random.Random`, whose output for a given seed is fixed for a given Python version (pinned: 3.12).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .model import Guest, Heater, Instance, Landmark, Provenance, Relation, Settings, Venue, Wind, Zone
from .rules import half_seats, is_critical
from .warmth import zone_warmth

MALE = ["Ramesh", "Suresh", "Mahesh", "Rajesh", "Anil", "Sunil", "Vijay", "Ajay", "Rohan", "Rahul", "Amit", "Sumit",
        "Vikram", "Arjun", "Karan", "Nikhil", "Harish", "Gopal", "Mohan", "Shyam", "Prakash", "Deepak", "Manoj",
        "Sanjay", "Rakesh", "Ashok", "Kishore", "Naveen", "Aditya", "Kabir", "Ishaan", "Dev", "Yash", "Aarav",
        "Vivaan", "Om", "Hari", "Bharat", "Pankaj", "Tarun"]
FEMALE = ["Sunita", "Anita", "Kavita", "Savita", "Rekha", "Meena", "Neha", "Pooja", "Priya", "Anjali", "Ritu",
          "Shalini", "Geeta", "Seema", "Asha", "Usha", "Lata", "Kamla", "Shanti", "Radha", "Sita", "Divya", "Sneha",
          "Nisha", "Payal", "Swati", "Aditi", "Ishita", "Myra", "Anaya", "Kiara", "Saanvi", "Tara", "Diya", "Riya",
          "Simran", "Megha", "Pallavi", "Jyoti", "Nirmala"]
SURNAMES = {"bride": ["Sharma", "Verma", "Gupta", "Agarwal", "Mishra", "Tiwari", "Saxena", "Srivastava"],
            "groom": ["Mehta", "Shah", "Patel", "Joshi", "Desai", "Kapoor", "Malhotra", "Khanna"]}
FRIEND_SURNAMES = ["Iyer", "Nair", "Reddy", "Rao", "Das", "Bose", "Singh", "Kaur", "Khan", "D'Souza", "Pillai",
                   "Menon", "Chatterjee", "Banerjee", "Kulkarni", "Jain"]


@dataclass
class GenConfig:
    guests: int = 400
    capacity_slack_pct: int = 15          # extra seats beyond what the seated guests need (can be negative)
    warm_seat_pct: int = 35               # share of needed seats that are warm
    accessible_pct: int = 35              # share of zones that are wheelchair accessible
    indoor_pct: int = 8
    sofa_pct: int = 15
    zone_capacities: tuple[int, ...] = (8, 10, 10, 12)
    wind_strength: int = 1
    feud_pct: float = 2.0                 # keep-apart pairs per 100 adults
    pref_lambda: float = 1.6              # mean soft preferences per guest
    pref_noise: float = 0.25              # share of preferences pointing outside the guest's own circle
    negative_pref_pct: int = 12
    decline_pct: int = 7
    maybe_pct: int = 4
    pending_pct: int = 4
    ghost_refs: int = 2                   # rules that mention people not on the list
    contradictions: bool = False          # allow feuds inside must-together blocks
    settings: Settings = field(default_factory=Settings)


class _Builder:
    def __init__(self, seed: int, cfg: GenConfig):
        self.rng = random.Random(seed)
        self.cfg = cfg
        self.guests: list[dict] = []
        self.spouse: list[tuple[int, int]] = []
        self.parent_infant: list[tuple[int, int]] = []
        self.circle: dict[int, str] = {}            # guest index -> circle (for preference bias)
        self.children: dict[int, list[int]] = {}

    def person(self, sex: str, surname: str, age: int, side: str, household: str, circle: str, **extra) -> int:
        first = self.rng.choice(MALE if sex == "m" else FEMALE)
        idx = len(self.guests)
        self.guests.append({"name": f"{first} {surname}", "sex": sex, "age": age, "side": side,
                            "household": household, "flags": set(), "tags": {circle}, **extra})
        self.circle[idx] = circle
        return idx

    def couple(self, surname, age, side, household, circle, widow_pct=0):
        h = self.person("m", surname, age, side, household, circle)
        w = self.person("f", surname, max(18, age - self.rng.randint(1, 6)), side, household, circle)
        if self.rng.randint(1, 100) <= widow_pct:
            self.guests[self.rng.choice((h, w))]["gone"] = True
        else:
            self.spouse.append((h, w))
        return h, w

    def family_branch(self, side: str, n: int):
        """Grandparents -> their children's households -> grandchildren -> great-grandchildren."""
        rng = self.rng
        surname = rng.choice(SURNAMES[side])
        circle = f"{side}-family-{n}"
        gp_house = f"{side}-{surname}-{n}-elders"
        g1, g2 = self.couple(surname, rng.randint(74, 92), side, gp_house, circle, widow_pct=35)
        if n == 0:
            for gp in (g1, g2):
                self.guests[gp]["flags"].add("vip")
        for c in range(rng.randint(3, 5)):
            house = f"{side}-{surname}-{n}-{c}"
            age = rng.randint(42, 70)
            if rng.random() < 0.5:                  # a son: keeps the surname
                p1, p2 = self.couple(surname, age, side, house, circle)
            else:                                   # a daughter, married into another family
                p1, p2 = self.couple(rng.choice(SURNAMES[side]), age, side, house, circle)
            child = p1 if self.guests[p1]["name"].split()[-1] == surname else p2
            for gp in (g1, g2):
                self.children.setdefault(gp, []).append(child)
            if n == 0 and c == 0:
                for p in (p1, p2):
                    self.guests[p]["flags"].add("vip")
            for k in range(rng.randint(0, 3)):
                kage = rng.randint(max(1, age - 40), age - 20)
                kid = self.person(rng.choice("mf"), self.guests[p1]["name"].split()[-1], kage, side, house, circle)
                if 24 <= kage <= 36 and rng.random() < 0.45:   # married grandchild with a spouse and maybe a baby
                    sp = self.person("f" if self.guests[kid]["sex"] == "m" else "m",
                                     self.guests[p1]["name"].split()[-1], kage + rng.randint(-3, 3), side, house, circle)
                    self.spouse.append((kid, sp))
                    if rng.random() < 0.35:
                        baby = self.person(rng.choice("mf"), self.guests[p1]["name"].split()[-1], rng.randint(0, 1),
                                           side, house, circle)
                        self.guests[baby]["flags"].add("infant")
                        mum = kid if self.guests[kid]["sex"] == "f" else sp
                        self.parent_infant.append((mum, baby))
                    elif rng.random() < 0.15:
                        mum = kid if self.guests[kid]["sex"] == "f" else sp
                        self.guests[mum]["flags"].add("pregnant")

    def friends(self, side: str, label: str, n: int, age_lo: int, age_hi: int):
        circle = f"{side}-{label}"
        for _ in range(n):
            age = self.rng.randint(age_lo, age_hi)
            sur = self.rng.choice(FRIEND_SURNAMES)
            house = f"{circle}-{len(self.guests)}"
            if self.rng.random() < 0.3:
                self.couple(sur, age, side, house, circle)
            else:
                self.person(self.rng.choice("mf"), sur, age, side, house, circle)


def _poisson(rng: random.Random, lam: float) -> int:
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


def generate(seed: int = 1, cfg: GenConfig | None = None) -> Instance:
    cfg = cfg or GenConfig()
    s = cfg.settings
    b = _Builder(seed, cfg)
    rng = b.rng

    # --- people ---------------------------------------------------------------------------------------------------
    branches = max(1, round(cfg.guests / 90))
    for n in range(branches):
        for side in ("bride", "groom"):
            b.family_branch(side, n)
    friend_groups = [("bride", "college", 22, 30), ("groom", "office", 25, 40), ("bride", "neighbours", 30, 70),
                     ("groom", "college", 22, 30), ("both", "parents-friends", 45, 70), ("bride", "office", 24, 35)]
    i = 0
    while sum(1 for g in b.guests if not g.get("gone")) < cfg.guests:
        side, label, lo, hi = friend_groups[i % len(friend_groups)]
        b.friends(side, f"{label}-{i // len(friend_groups)}", rng.randint(6, 14), lo, hi)
        i += 1
    keep = [k for k, g in enumerate(b.guests) if not g.get("gone")][: cfg.guests]
    keep_set = set(keep)
    new_id = {k: f"g{n + 1:04d}" for n, k in enumerate(keep)}

    # --- flags ------------------------------------------------------------------------------------------------------
    for k in keep:
        g = b.guests[k]
        if g["age"] >= 75:
            r = rng.random()
            if r < 0.18:
                g["flags"].add("wheelchair")
            elif r < 0.40:
                g["flags"].add("walker")
        if g["age"] >= 60 and rng.random() < 0.25:
            g["flags"].add("health_sensitive")

    # --- RSVP (households tend to decide together) --------------------------------------------------------------
    house_rsvp: dict[str, str] = {}
    for k in keep:
        h = b.guests[k]["household"]
        if h not in house_rsvp:
            r = rng.randint(1, 100)
            house_rsvp[h] = ("declined" if r <= cfg.decline_pct else "maybe" if r <= cfg.decline_pct + cfg.maybe_pct
                             else "pending" if r <= cfg.decline_pct + cfg.maybe_pct + cfg.pending_pct else "confirmed")

    guests = [Guest(id=new_id[k], name=b.guests[k]["name"], side=b.guests[k]["side"],
                    household=b.guests[k]["household"], age=b.guests[k]["age"], flags=sorted(b.guests[k]["flags"]),
                    diet=rng.choice(["veg", "veg", "jain", "nonveg", "nonveg"]),
                    languages=["hindi"] + (["english"] if rng.random() < 0.6 else []),
                    rsvp=house_rsvp[b.guests[k]["household"]], tags=sorted(b.guests[k]["tags"]))
              for k in keep]
    by_id = {g.id: g for g in guests}

    # --- hard relations -------------------------------------------------------------------------------------------
    src = Provenance(channel="generator", rule_id=f"seed-{seed}")
    rels: list[Relation] = []
    together: set[tuple[str, str]] = set()

    def must(a: int, c: int):
        if a in keep_set and c in keep_set:
            x, y = sorted((new_id[a], new_id[c]))
            together.add((x, y))
            rels.append(Relation(a=x, b=y, kind="must_together", source=src))

    for h, w in b.spouse:
        must(h, w)
    for mum, baby in b.parent_infant:
        must(mum, baby)
    # Caregivers: a wheelchair user sits with their spouse, or else an adult child.
    spouse_of = {**{h: w for h, w in b.spouse}, **{w: h for h, w in b.spouse}}
    for k in keep:
        if "wheelchair" in b.guests[k]["flags"]:
            sp = spouse_of.get(k)
            if sp is None or sp not in keep_set or "wheelchair" in b.guests[sp]["flags"]:
                kids = [c for c in b.children.get(k, []) if c in keep_set]
                if kids:
                    must(k, kids[0])

    # Union-find over must-together, to avoid feuds inside a block (unless contradictions are wanted).
    parent = {g.id: g.id for g in guests}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, c in together:
        parent[find(a)] = find(c)

    adults = [g.id for g in guests if (g.age or 0) >= 18]
    n_feuds = round(len(adults) * cfg.feud_pct / 100)
    feuds: set[tuple[str, str]] = set()
    tries = 0
    while len(feuds) < n_feuds and tries < n_feuds * 50:
        tries += 1
        a = rng.choice(adults)
        same_side = [x for x in adults if by_id[x].side == by_id[a].side and x != a]
        c = rng.choice(same_side if same_side and rng.random() < 0.6 else adults)
        if a == c:
            continue
        pair = tuple(sorted((a, c)))
        if not cfg.contradictions and find(a) == find(c):
            continue
        if pair in feuds:
            continue
        feuds.add(pair)
        rels.append(Relation(a=pair[0], b=pair[1], kind="keep_apart", source=src))

    # --- soft preferences (messy on purpose) ----------------------------------------------------------------------
    by_circle: dict[str, list[str]] = {}
    for k in keep:
        by_circle.setdefault(b.circle[k], []).append(new_id[k])
    ids = [g.id for g in guests]
    for k in keep:
        me = new_id[k]
        for _ in range(_poisson(rng, cfg.pref_lambda)):
            pool = by_circle[b.circle[k]] if rng.random() >= cfg.pref_noise else ids
            other = rng.choice(pool)
            if other == me:
                continue
            w = rng.randint(1, 5)
            if rng.randint(1, 100) <= cfg.negative_pref_pct:
                w = -w
            rels.append(Relation(a=me, b=other, kind="prefer", weight=w, source=src))
    for n in range(cfg.ghost_refs):
        rels.append(Relation(a=rng.choice(ids), b=f"ghost-{n + 1}", kind="prefer", weight=2, source=src))

    # --- venue ------------------------------------------------------------------------------------------------------
    seated = [g for g in guests if g.seated]
    need = sum(half_seats(g, s) for g in seated)
    target = math.ceil(need * (100 + cfg.capacity_slack_pct) / 100)
    zones: list[Zone] = []
    total = 0
    while total < target:
        n = len(zones)
        sofa = rng.randint(1, 100) <= cfg.sofa_pct
        cap = 6 if sofa else rng.choice(cfg.zone_capacities)
        zones.append(Zone(id=f"Z{n + 1:02d}", name=f"{'Sofa' if sofa else 'Table'} {n + 1}",
                          kind="sofa_cluster" if sofa else "round_table", capacity=cap))
        total += 2 * cap
    cols = max(1, math.ceil(math.sqrt(len(zones) * 1.5)))
    spacing = 40
    for n, z in enumerate(zones):
        r, c = divmod(n, cols)
        zones[n] = z.model_copy(update={"x": 30 + c * spacing, "y": 60 + r * spacing})
    rows = math.ceil(len(zones) / cols)
    width, depth = 30 + cols * spacing, 60 + rows * spacing
    # Indoor zones: the left-most column (a hall); accessible zones: nearest the entrance (south).
    n_indoor = round(len(zones) * cfg.indoor_pct / 100)
    for n in sorted(range(len(zones)), key=lambda n: (zones[n].x, zones[n].y))[:n_indoor]:
        zones[n] = zones[n].model_copy(update={"indoor": True})
    n_access = max(1, round(len(zones) * cfg.accessible_pct / 100))
    for n in sorted(range(len(zones)), key=lambda n: (-zones[n].y, zones[n].x))[:n_access]:
        zones[n] = zones[n].model_copy(update={"accessible": True})

    landmarks = [Landmark(kind="stage", x=width // 2, y=10), Landmark(kind="dj", x=width, y=10),
                 Landmark(kind="entrance", x=width // 2, y=depth + 30), Landmark(kind="washroom", x=0, y=depth),
                 Landmark(kind="washroom", x=width + 20, y=depth // 2),
                 Landmark(kind="counter_veg", x=width // 4, y=depth + 15),
                 Landmark(kind="counter_jain", x=width // 2, y=depth + 15),
                 Landmark(kind="counter_nonveg", x=3 * width // 4, y=depth + 15)]
    wind = Wind(direction=rng.choice(["N", "E", "S", "W"]), strength=cfg.wind_strength)

    # Heaters: add one at a time next to a cold zone until enough seats are warm.
    warm_target = math.ceil(need * cfg.warm_seat_pct / 100)
    heaters: list[Heater] = []
    order = list(range(len(zones)))
    rng.shuffle(order)
    venue = Venue(zones=zones, heaters=heaters, landmarks=landmarks, wind=wind)

    def warm_seats(v: Venue) -> int:
        w = zone_warmth(v)
        return sum(2 * z.capacity for z in v.zones if w[z.id] >= s.warm_threshold)
    for n in order:
        if warm_seats(venue) >= warm_target:
            break
        if zone_warmth(venue)[zones[n].id] >= s.warm_threshold:
            continue
        heaters.append(Heater(id=f"H{len(heaters) + 1}", x=zones[n].x + 5, y=zones[n].y + 5,
                              power=2 if wind.strength >= 2 else 1))
        venue = venue.model_copy(update={"heaters": list(heaters)})

    # Make sure the wedding is solvable on accessibility (the knobs control warmth scarcity, not this).
    inst = Instance(event_name=f"Synthetic wedding (seed {seed})", guests=guests, relations=rels, venue=venue,
                    settings=s)
    return _ensure_accessible(inst)


def _ensure_accessible(inst: Instance) -> Instance:
    s = inst.settings
    seated = {g.id: g for g in inst.guests if g.seated}
    wheel = sum(half_seats(g, s) + 4 for g in seated.values() if g.has("wheelchair"))   # + a companion's seats
    zones = list(inst.venue.zones)
    acc = sum(2 * z.capacity for z in zones if z.accessible)
    for n in sorted(range(len(zones)), key=lambda n: (-zones[n].y, zones[n].x)):
        if acc >= wheel * 2:
            break
        if not zones[n].accessible:
            zones[n] = zones[n].model_copy(update={"accessible": True})
            acc += 2 * zones[n].capacity
    # Guests who must be warm and use a wheelchair need a zone that is both: make the biggest warm zones accessible.
    if any(g.has("wheelchair") and is_critical(g, s) for g in seated.values()):
        warmth = zone_warmth(inst.venue)
        warm = sorted((n for n in range(len(zones)) if warmth[zones[n].id] >= s.warm_threshold),
                      key=lambda n: (-zones[n].capacity, zones[n].id))
        for n in warm[:2]:
            zones[n] = zones[n].model_copy(update={"accessible": True})
    return inst.model_copy(update={"venue": inst.venue.model_copy(update={"zones": zones})})


def critical_count(inst: Instance) -> int:
    return sum(1 for g in inst.guests if g.seated and is_critical(g, inst.settings))
