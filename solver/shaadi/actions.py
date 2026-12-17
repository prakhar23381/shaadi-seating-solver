"""The fixed list of actions. Every input channel (sheet, tags, notes parser, rule builder, AI suggestion) can only
produce these, and only confirmed actions are applied to an instance."""
from __future__ import annotations

from itertools import combinations
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from .model import Diet, Flag, Guest, Instance, Provenance, Relation, Rsvp, Side
from .preprocess import Issue

MAX_GROUP = 60


class _Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Provenance | None = None


class Selector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(default_factory=list)
    side: Side | None = None
    household: str | None = None
    tag: str | None = None
    flag: Flag | None = None
    age_min: int | None = None
    age_max: int | None = None

    def matches(self, g: Guest) -> bool:
        if self.ids and g.id not in self.ids:
            return False
        if self.side and g.side != self.side:
            return False
        if self.household and g.household != self.household:
            return False
        if self.tag and self.tag.casefold() not in g.tags:
            return False
        if self.flag and not g.has(self.flag):
            return False
        if self.age_min is not None and (g.age is None or g.age < self.age_min):
            return False
        if self.age_max is not None and (g.age is None or g.age > self.age_max):
            return False
        return True


class AddGuests(_Action):
    type: Literal["add_guests"] = "add_guests"
    guests: list[Guest]


class UpdateGuest(_Action):
    type: Literal["update_guest"] = "update_guest"
    guest: str
    add_flags: list[Flag] = Field(default_factory=list)
    remove_flags: list[Flag] = Field(default_factory=list)
    age: int | None = Field(None, ge=0, le=120)
    diet: Diet | None = None
    languages: list[str] | None = None


class SetRsvp(_Action):
    type: Literal["set_rsvp"] = "set_rsvp"
    guests: list[str]
    rsvp: Rsvp


class MustTogether(_Action):
    type: Literal["must_together"] = "must_together"
    a: str
    b: str


class KeepApart(_Action):
    type: Literal["keep_apart"] = "keep_apart"
    a: str
    b: str


class Prefer(_Action):
    type: Literal["prefer"] = "prefer"
    a: str
    b: str
    weight: int = Field(ge=-5, le=5)


class GroupTogether(_Action):
    type: Literal["group_together"] = "group_together"
    selector: Selector
    weight: int = Field(3, ge=1, le=5)


class Pin(_Action):
    type: Literal["pin"] = "pin"
    guest: str
    zone: str | None                               # None removes the pin


class SetZone(_Action):
    type: Literal["set_zone"] = "set_zone"
    zone: str
    status: Literal["active", "unavailable"] | None = None
    accessible: bool | None = None


class SetHeater(_Action):
    type: Literal["set_heater"] = "set_heater"
    heater: str
    status: Literal["on", "failed"]


Action = Annotated[Union[AddGuests, UpdateGuest, SetRsvp, MustTogether, KeepApart, Prefer, GroupTogether, Pin, SetZone,
                         SetHeater], Field(discriminator="type")]


class ActionList(BaseModel):
    actions: list[Action]


def apply_actions(inst: Instance, actions: list) -> tuple[Instance, list[Issue]]:
    """Apply confirmed actions in order. Actions that can't apply are skipped with an issue; nothing is guessed."""
    guests = {g.id: g for g in inst.guests}
    order = [g.id for g in inst.guests]
    relations = list(inst.relations)
    zones = {z.id: z for z in inst.venue.zones}
    heaters = {h.id: h for h in inst.venue.heaters}
    issues: list[Issue] = []

    def bad(code, msg, gs=()):
        issues.append(Issue(severity="warning", code=code, message=msg, guests=list(gs)))

    def known(*ids) -> bool:
        missing = [i for i in ids if i not in guests]
        if missing:
            bad("ACTION_UNKNOWN_GUEST", f"Skipped: unknown guest(s) {', '.join(missing)}.")
        return not missing

    for act in actions:
        src = act.source
        if isinstance(act, AddGuests):
            for g in act.guests:
                if g.id in guests:
                    bad("ACTION_DUPLICATE_GUEST", f"Skipped adding {g.name}: id {g.id} already exists.", [g.id])
                    continue
                guests[g.id] = g
                order.append(g.id)
        elif isinstance(act, UpdateGuest):
            if not known(act.guest):
                continue
            g = guests[act.guest]
            upd: dict = {"flags": sorted((set(g.flags) | set(act.add_flags)) - set(act.remove_flags))}
            if act.age is not None:
                upd["age"] = act.age
            if act.diet is not None:
                upd["diet"] = act.diet
            if act.languages is not None:
                upd["languages"] = act.languages
            guests[g.id] = Guest.model_validate({**g.model_dump(), **upd})
        elif isinstance(act, SetRsvp):
            if known(*act.guests):
                for gid in act.guests:
                    guests[gid] = guests[gid].model_copy(update={"rsvp": act.rsvp})
        elif isinstance(act, (MustTogether, KeepApart)):
            if known(act.a, act.b):
                relations.append(Relation(a=act.a, b=act.b, kind=act.type, source=src))
        elif isinstance(act, Prefer):
            if act.weight == 0:
                bad("ACTION_ZERO_WEIGHT", "Skipped a preference with weight 0.")
            elif known(act.a, act.b):
                relations.append(Relation(a=act.a, b=act.b, kind="prefer", weight=act.weight, source=src))
        elif isinstance(act, GroupTogether):
            members = [gid for gid in sorted(guests) if act.selector.matches(guests[gid])]
            if len(members) < 2:
                bad("ACTION_EMPTY_GROUP", "Skipped a group rule that matches fewer than 2 guests.")
            elif len(members) > MAX_GROUP:
                bad("ACTION_GROUP_TOO_BIG", f"Skipped a group rule matching {len(members)} guests (max {MAX_GROUP}).",
                    members[:5])
            else:
                for a, b in combinations(members, 2):
                    relations.append(Relation(a=a, b=b, kind="prefer", weight=act.weight, source=src))
        elif isinstance(act, Pin):
            if known(act.guest):
                guests[act.guest] = guests[act.guest].model_copy(update={"pinned_zone": act.zone})
        elif isinstance(act, SetZone):
            if act.zone not in zones:
                bad("ACTION_UNKNOWN_ZONE", f"Skipped: unknown zone {act.zone}.")
                continue
            upd = {k: v for k, v in (("status", act.status), ("accessible", act.accessible)) if v is not None}
            zones[act.zone] = zones[act.zone].model_copy(update=upd)
        elif isinstance(act, SetHeater):
            if act.heater not in heaters:
                bad("ACTION_UNKNOWN_HEATER", f"Skipped: unknown heater {act.heater}.")
                continue
            heaters[act.heater] = heaters[act.heater].model_copy(update={"status": act.status})

    venue = inst.venue.model_copy(update={"zones": [zones[z.id] for z in inst.venue.zones],
                                          "heaters": [heaters[h.id] for h in inst.venue.heaters]})
    out = inst.model_copy(update={"guests": [guests[i] for i in order], "relations": relations, "venue": venue})
    return out, issues
