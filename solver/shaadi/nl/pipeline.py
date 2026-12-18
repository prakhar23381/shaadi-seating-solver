"""Parse one note end to end:

  1. exact tags (#wheelchair, @apart:Name) go through the tag parser, as before;
  2. the primary extractor proposes rules for the rest (the rule-based extractor stands in if it fails);
  3. every proposal goes through the deterministic checks;
  4. a second, independent extraction (another model) and the rule-based extractor are compared with it:
     a rule only one model found, or two models read differently, is flagged;
  5. clauses no proposal or tag used are listed, so an omission is visible.

Nothing here changes the instance. The planner confirms proposals (confirm()), which turns them into actions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..model import Guest
from ..resolve import NameIndex, Question, norm_name
from ..tags import parse_tags
from .baseline import LANGUAGES, RuleExtractor
from .checks import Checked, Context, check
from .lexicon import DIET_CUES, FLAG_CUES, words
from .llm import ExtractError, Extraction, Extractor
from .render import render
from .roster import build_roster, entry
from .schema import PROMPT_VERSION

_CLAUSE = re.compile(r"[^.;!?\n।|]+")
_FILLER = {"please", "plz", "pls", "thanks", "thank", "you", "ok", "okay", "ji", "haan", "and", "aur", "the", "a",
           "hai", "hain", "bhi", "also", "note", "fyi"}


@dataclass
class NoteParse:
    guest: str
    note: str
    row: int | None
    tag_actions: list
    questions: list[Question]
    proposals: list[Checked]
    uncovered: list[dict]
    extractors: dict[str, dict]
    rendered: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "guest": self.guest, "note": self.note, "row": self.row, "prompt_version": PROMPT_VERSION,
            "tag_actions": [a.model_dump(mode="json") for a in self.tag_actions],
            "questions": [q.model_dump(mode="json") for q in self.questions],
            "proposals": [{
                "id": c.id, "status": c.status, "model": c.model, "kind": c.raw.kind, "hard": c.hard,
                "bulk_ok": c.bulk_ok, "quote": c.raw.quote, "span": list(c.span) if c.span else None,
                "text": self.rendered.get(c.id, ""), "reasons": [r.to_json() for r in c.reasons],
                "agreed_by": c.agreed_by, "raw": c.raw.model_dump(exclude_none=True),
                "action": c.action.model_dump(mode="json") if c.action is not None else None,
            } for c in self.proposals],
            "uncovered": self.uncovered,
            "extractors": self.extractors,
        }


def _run(ex: Extractor, note: str, owner: dict, roster: list[dict], log: dict) -> Extraction | None:
    try:
        out = ex.extract(note, owner, roster)
    except ExtractError as e:
        log[ex.model] = {"ok": False, "error": str(e)}
        return None
    log[ex.model] = {"ok": True, "cached": out.cached, "usage": out.usage, "invalid": len(out.invalid),
                     "proposals": len(out.proposals)}
    return out


def _checked(ext: Extraction, ctx: Context) -> list[Checked]:
    out: list[Checked] = []
    seen: dict[tuple, Checked] = {}
    for bad in ext.invalid:
        from .schema import RawProposal
        c = Checked(raw=RawProposal(kind="flag", quote=str(bad["item"])[:400] or "?"), model=ext.model)
        c.add("reject", "SCHEMA", f"Malformed proposal: {bad['error']}.")
        out.append(c)
    for raw in ext.proposals:
        c = check(raw, ext.model, ctx)
        if c.status != "rejected":
            k = c.key()
            if k in seen:                                # the same rule twice from one model: keep the first
                continue
            seen[k] = c
        out.append(c)
    return out


def _same_reading(a: Checked, b: Checked) -> bool:
    return a.raw.kind == b.raw.kind and a.raw.strength == b.raw.strength


def compare(primary: list[Checked], other: list[Checked], name: str, flag_missing: bool) -> list[Checked]:
    """Mark agreement with another extraction. Returns the other's live proposals the primary didn't make."""
    live = {c.key(): c for c in other if c.status != "rejected"}
    used = set()
    for c in primary:
        if c.status == "rejected":
            continue
        o = live.get(c.key())
        if o is None:
            if flag_missing:
                c.add("flag", "SECOND_MISSED", f"The second extraction ({name}) didn't find this.")
            continue
        used.add(c.key())
        if _same_reading(c, o):
            if name not in c.agreed_by:
                c.agreed_by.append(name)
        elif flag_missing:
            what = f"{o.raw.kind}{' (' + o.raw.strength + ')' if o.raw.strength else ''}"
            c.add("flag", "SECOND_DISAGREES", f"The second extraction ({name}) read this as {what}.")
    return [o for k, o in live.items() if k not in used]


def mentions(text: str, index: NameIndex) -> set[str]:
    """Guests a piece of text names: a full name, or a first name only one guest has."""
    t = " " + norm_name(text) + " "
    found = {gid for full, ids in index.by_full.items() if full and f" {full} " in t for gid in ids}
    for w in t.split():
        ids = index.by_first.get(w, [])
        if len(ids) == 1:
            found.add(ids[0])
    return {g for g in found if index.guests[g].rsvp != "declined"}


def _fact_signal(text: str) -> bool:
    ws = set(words(text))
    cues = set().union(*FLAG_CUES.values(), *DIET_CUES.values(), LANGUAGES) - {"guest", "special", "important",
                                                                               "non", "pet", "chal", "ek"}
    return bool(re.search(r"\d", text)) or bool(ws & cues)


def uncovered(note: str, spans: list[tuple[int, int]], refs: list[tuple[tuple[int, int], set[str]]] | None = None,
              index: NameIndex | None = None) -> list[dict]:
    """Parts of the note no proposal or tag used, so an omission is visible:
    - a clause nothing used (unless it's only filler: "thank you ji");
    - inside a used clause, a comma-separated part that names a guest or states a fact (a number, "wheelchair",
      "jain") that nothing used;
    - a guest named in a clause that no rule from that clause involves."""
    def hit(s: int, e: int) -> bool:
        return any(a < e and s < b for a, b in spans)

    out = []
    for m in _CLAUSE.finditer(note):
        s, e = m.start(), m.end()
        text = m.group(0).strip()
        if not text:
            continue
        lead = len(m.group(0)) - len(m.group(0).lstrip())
        if not hit(s, e):
            if [w for w in words(text) if w not in _FILLER]:
                out.append({"span": [s + lead, s + lead + len(text)], "text": text, "why": "not used"})
            continue
        if index is None:
            continue
        for part in re.finditer(r"[^,]+", m.group(0)):
            ps, pe, pt = s + part.start(), s + part.end(), part.group(0).strip()
            if pt and not hit(ps, pe) and (mentions(pt, index) or _fact_signal(pt)):
                pl = len(part.group(0)) - len(part.group(0).lstrip())
                out.append({"span": [ps + pl, ps + pl + len(pt)], "text": pt, "why": "not used"})
        used = set().union(*[ids for (a, b), ids in (refs or []) if a < e and s < b])
        missing = sorted(mentions(text, index) - used)
        if missing:
            names = ", ".join(index.guests[g].name for g in missing)
            out.append({"span": [s + lead, s + lead + len(text)], "text": text,
                        "why": f"names {names}, but no rule here involves them", "guests": missing})
    return out


def _refs(act) -> set[str]:
    return {v for k in ("a", "b", "guest") if isinstance(v := getattr(act, k, None), str)}


def parse_note(note: str, owner_id: str, guests: list[Guest], primary: Extractor, second: Extractor | None = None,
               baseline: Extractor | None = None, row: int | None = None, index: NameIndex | None = None) -> NoteParse:
    gmap = {g.id: g for g in guests}
    owner = gmap[owner_id]
    index = index or NameIndex(guests)
    baseline = baseline or RuleExtractor()
    tags = parse_tags(note, owner_id, index, row)
    ctx = Context(note=note, owner=owner, guests=gmap, index=index, row=row)
    log: dict[str, dict] = {}
    proposals: list[Checked] = []
    if words(tags.remainder):
        roster = build_roster(guests, owner, note)
        me = entry(owner)
        first = _run(primary, note, me, roster, log)
        fell_back = first is None and primary.model != baseline.model
        if first is None:
            first = _run(baseline, note, me, roster, log) if fell_back else None
        if first is not None:
            proposals = _checked(first, ctx)
        if second is not None and second.model != (first.model if first else None):
            sec = _run(second, note, me, roster, log)
            if sec is not None:
                for extra in compare(proposals, _checked(sec, ctx), second.model, flag_missing=True):
                    extra.add("flag", "ONLY_SECOND", f"Only the second extraction ({second.model}) found this.")
                    proposals.append(extra)
        if first is not None and baseline.model not in (first.model, second.model if second else None):
            base = _run(baseline, note, me, roster, log)
            if base is not None:
                compare(proposals, _checked(base, ctx), baseline.model, flag_missing=False)
        if fell_back:
            for c in proposals:
                c.add("info", "FALLBACK", f"{primary.model} was unavailable; the rule-based parser made this.")
    proposals.sort(key=lambda c: (c.span or (10**9, 0), c.raw.kind, c.model))
    spans = [p.source.span for p in tags.actions if p.source and p.source.span]
    spans += [c.span for c in proposals if c.span and c.status != "rejected"]
    refs = [(p.source.span, _refs(p)) for p in tags.actions if p.source and p.source.span]
    refs += [(c.span, {c.subject, c.other} - {None}) for c in proposals if c.span and c.status != "rejected"]
    questions = list(tags.questions) + [q for c in proposals if c.status != "rejected" for q in c.questions]
    res = NoteParse(guest=owner_id, note=note, row=row, tag_actions=tags.actions, questions=questions,
                    proposals=proposals, uncovered=uncovered(note, spans, refs, index), extractors=log)
    res.rendered = {c.id: render(c, index) for c in proposals}
    return res


def confirm(parse: NoteParse, accept: list[str], by: str) -> list:
    """Turn the proposals the planner accepted into actions, stamped with who confirmed them. Rejected proposals
    can't be accepted; unknown ids are an error."""
    byid = {c.id: c for c in parse.proposals}
    out = []
    for pid in accept:
        c = byid.get(pid)
        if c is None:
            raise KeyError(f"unknown proposal {pid}")
        if c.status == "rejected" or c.action is None:
            raise ValueError(f"proposal {pid} was rejected by the checks and can't be accepted")
        act = c.action.model_copy(deep=True)
        act.source = act.source.model_copy(update={"confirmed_by": by})
        out.append(act)
    return out
