"""Plan versions, diffs and the proposed -> accepted lifecycle.

Automatic re-solves only ever *propose*. A planner accepts (or rejects) each proposal. Every re-solve is anchored on
the last accepted plan, so the accepted history is a pure function of the ordered change log: replaying it
reproduces every accepted plan exactly.

Pure data and functions; storage (DynamoDB) wraps this in Phase 4.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .canonical import plan_hash
from .model import Instance, Plan
from .preprocess import prepare
from .solve import SolveResult

PlanStatus = Literal["proposed", "accepted", "superseded", "rejected"]


# ---------------------------------------------------------------------------------------------------------------- diff
class Move(BaseModel):
    guest: str
    name: str
    from_zone: str
    to_zone: str
    reason: str


class PlanDiff(BaseModel):
    moved: list[Move] = Field(default_factory=list)
    added: list[str] = Field(default_factory=list)          # newly seated
    removed: list[str] = Field(default_factory=list)        # no longer seated (declined, deleted)
    lost_warmth: dict[int, list[str]] = Field(default_factory=dict)    # tier -> guests warm before, cold now
    gained_warmth: dict[int, list[str]] = Field(default_factory=dict)
    summary: str = ""


def diff(old_inst: Instance, old: Plan, new_inst: Instance, new: Plan) -> PlanDiff:
    """What changed between two plans, judged against each plan's own instance (warmth can change underneath a
    guest who never moved, for example when a heater fails)."""
    po, pn = prepare(old_inst), prepare(new_inst)
    a, b = old.assignment, new.assignment
    out = PlanDiff()
    out.added = sorted(g for g in b if g not in a)
    out.removed = sorted(g for g in a if g not in b)
    for g in sorted(set(a) & set(b)):
        if a[g] != b[g]:
            out.moved.append(Move(guest=g, name=pn.guests[g].name, from_zone=a[g], to_zone=b[g],
                                  reason=_reason(g, a[g], b[g], pn, a, b)))
    for g in sorted(set(a) & set(b)):
        t = pn.tiers.get(g, 3)
        was = a[g] in po.warmth and po.warm(a[g])
        now = b[g] in pn.warmth and pn.warm(b[g])
        if was and not now:
            out.lost_warmth.setdefault(t, []).append(g)
        elif now and not was:
            out.gained_warmth.setdefault(t, []).append(g)
    out.summary = _summary(out)
    return out


def _reason(g: str, z0: str, z1: str, pn, a: dict[str, str], b: dict[str, str]) -> str:
    zones = pn.instance.venue.zones
    zmap = {z.id: z for z in zones}
    if z0 not in zmap or zmap[z0].status != "active":
        return f"{z0} is no longer available"
    t = pn.tiers.get(g, 3)
    if t <= 2 and not pn.warm(z0) and pn.warm(z1):
        return f"{z0} went cold; moved to warm {z1}"
    core = pn.core_of.get(g)
    if core:
        mates = [m for m in pn.guests if pn.core_of.get(m) == core and m != g]
        if any(m not in a for m in mates):
            return "seated with a newly confirmed companion"
    return "made room for the change"


def _summary(d: PlanDiff) -> str:
    parts = [f"{len(d.moved)} guest{'s' if len(d.moved) != 1 else ''} moved"]
    if d.added:
        parts.append(f"{len(d.added)} newly seated")
    if d.removed:
        parts.append(f"{len(d.removed)} no longer seated")
    t1, t2 = len(d.lost_warmth.get(1, [])), len(d.lost_warmth.get(2, []))
    parts.append(f"{t1} of the most vulnerable lost warmth")
    if t2:
        parts.append(f"{t2} elder{'s' if t2 != 1 else ''} or limited-mobility guest{'s' if t2 != 1 else ''} "
                     f"lost warmth")
    regained = len(d.gained_warmth.get(1, [])) + len(d.gained_warmth.get(2, []))
    if regained:
        parts.append(f"{regained} re-warmed")
    return ", ".join(parts) + "."


# ----------------------------------------------------------------------------------------------------------- lifecycle
class PlanError(ValueError):
    pass


class PlanVersion(BaseModel):
    version: int
    parent: int | None                  # the accepted version it was anchored on
    trigger: str                        # "initial", "late RSVPs (10)", "heater H3 failed", "rollback to v2", ...
    status: PlanStatus
    instance: Instance
    assignment: dict[str, str]
    objective: dict[str, int] = Field(default_factory=dict)
    plan_hash: str
    instance_hash: str | None = None
    anchor_hash: str | None = None
    diff: PlanDiff | None = None

    @property
    def plan(self) -> Plan:
        return Plan(assignment=self.assignment)


class PlanBook(BaseModel):
    versions: list[PlanVersion] = Field(default_factory=list)

    # -- queries --
    def get(self, v: int) -> PlanVersion:
        if not 1 <= v <= len(self.versions):
            raise PlanError(f"no plan version {v}")
        return self.versions[v - 1]

    @property
    def accepted(self) -> PlanVersion | None:
        return next((p for p in reversed(self.versions) if p.status == "accepted"), None)

    @property
    def latest_proposal(self) -> PlanVersion | None:
        return next((p for p in reversed(self.versions) if p.status == "proposed"), None)

    # -- transitions --
    def propose(self, inst: Instance, result: SolveResult, trigger: str) -> PlanVersion:
        """Record a solver result as a proposal. A re-solve anchored on anything but the current accepted plan is
        stale (a newer plan was accepted while it ran) and is refused."""
        if result.status not in ("optimal", "feasible"):
            raise PlanError(f"cannot propose a {result.status} result")
        cur = self.accepted
        anchor = result.manifest.anchor_hash if result.manifest else None
        if cur is not None and anchor != cur.plan_hash:
            raise PlanError("stale result: it was not anchored on the current accepted plan")
        for p in self.versions:                    # only the newest proposal can be accepted
            if p.status == "proposed":
                p.status = "superseded"
        d = diff(cur.instance, cur.plan, inst, result.plan) if cur else None
        pv = PlanVersion(version=len(self.versions) + 1, parent=cur.version if cur else None, trigger=trigger,
                         status="proposed", instance=inst, assignment=dict(result.assignment),
                         objective=dict(result.objective), plan_hash=plan_hash(result.assignment),
                         instance_hash=result.manifest.instance_hash if result.manifest else None,
                         anchor_hash=anchor, diff=d)
        self.versions.append(pv)
        return pv

    def accept(self, v: int) -> PlanVersion:
        p = self.get(v)
        if p.status != "proposed":
            raise PlanError(f"v{v} is {p.status}; only the latest proposal can be accepted")
        cur = self.accepted
        if cur is not None:
            cur.status = "superseded"
        p.status = "accepted"
        return p

    def reject(self, v: int) -> PlanVersion:
        p = self.get(v)
        if p.status != "proposed":
            raise PlanError(f"v{v} is {p.status}; only a proposal can be rejected")
        p.status = "rejected"
        return p

    def rollback(self, v: int) -> PlanVersion:
        """Make an earlier accepted plan current again, as a new accepted version (history is never rewritten)."""
        old = self.get(v)
        if old.status not in ("superseded", "accepted"):
            raise PlanError(f"v{v} was never accepted")
        cur = self.accepted
        if cur is not None and cur.version == v:
            return cur
        for p in self.versions:
            if p.status == "proposed":
                p.status = "superseded"
        d = diff(cur.instance, cur.plan, old.instance, old.plan) if cur else None
        if cur is not None:
            cur.status = "superseded"
        pv = old.model_copy(update={"version": len(self.versions) + 1, "parent": cur.version if cur else None,
                                    "trigger": f"rollback to v{v}", "status": "accepted",
                                    "anchor_hash": cur.plan_hash if cur else None, "diff": d})
        self.versions.append(pv)
        return pv
