"""Deterministic checks on one proposal. They can prove some proposals wrong and point at suspicious ones; they can't
prove a proposal right. So the outcome is never a score:

  rejected   a check proved it wrong (the quote isn't in the note, the name isn't in the quote, unknown guest, ...)
  flagged    a check found something a person should look at (cue words disagree, relationship word, ambiguous name)
  no issues  no check fired. That is not the same as correct: the planner still confirms every rule.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Literal

from ..actions import KeepApart, MustTogether, Prefer, UpdateGuest
from ..model import Guest, Provenance
from ..resolve import NameIndex, Question, norm_name
from .lexicon import APART, DIET_CUES, FLAG_CUES, NEGATIONS, TOGETHER, hard_cues, kin_rule, kinship_words, norm, \
    polarity, words
from .roster import close
from .schema import PROMPT_VERSION, RawProposal

Level = Literal["reject", "flag", "info"]
Status = Literal["rejected", "flagged", "no_issues"]


@dataclass
class Reason:
    level: Level
    code: str
    text: str

    def to_json(self) -> dict:
        return {"level": self.level, "code": self.code, "text": self.text}


@dataclass
class Checked:
    raw: RawProposal
    model: str
    reasons: list[Reason] = field(default_factory=list)
    span: tuple[int, int] | None = None
    subject: str | None = None
    other: str | None = None
    action: object | None = None                 # an Action, when not rejected
    questions: list[Question] = field(default_factory=list)
    agreed_by: list[str] = field(default_factory=list)

    @property
    def status(self) -> Status:
        if any(r.level == "reject" for r in self.reasons):
            return "rejected"
        if any(r.level == "flag" for r in self.reasons):
            return "flagged"
        return "no_issues"

    @property
    def hard(self) -> bool:
        return self.raw.kind in ("together", "apart") and self.raw.strength == "must"

    @property
    def bulk_ok(self) -> bool:
        """Only unflagged soft rules and facts may be accepted in bulk; hard rules always need their own click."""
        return self.status == "no_issues" and not self.hard

    def key(self) -> tuple:
        """What the proposal means, for comparing two extractors' answers."""
        r = self.raw
        if r.kind in ("together", "apart"):
            return ("rel", frozenset((self.subject, self.other)))
        value = {"flag": r.flag, "diet": r.diet, "age": r.age,
                 "language": tuple(sorted(norm(x) for x in (r.languages or [])))}[r.kind]
        return (r.kind, self.subject, value)

    @property
    def id(self) -> str:
        # Stable across processes: a frozenset's repr follows the per-process string hash seed, so a note read on one
        # Lambda container and confirmed on another got a different id ("unknown proposal"). Sort the pair instead.
        k = tuple(tuple(sorted(x, key=str)) if isinstance(x, frozenset) else x for x in self.key())
        blob = repr((self.model, k, self.raw.kind, self.raw.strength, self.span))
        return hashlib.sha1(blob.encode()).hexdigest()[:10]

    def add(self, level: Level, code: str, text: str) -> None:
        self.reasons.append(Reason(level, code, text))


# ---------------------------------------------------------------------------------------------------------- helpers


def locate(note: str, quote: str) -> tuple[int, int] | None:
    """Where the quote occurs in the note: exact, else ignoring case and runs of whitespace."""
    i = note.find(quote)
    if i >= 0:
        return (i, i + len(quote))
    parts = quote.split()
    if not parts:
        return None
    m = re.search(r"\s+".join(re.escape(p) for p in parts), note, re.I)
    return (m.start(), m.end()) if m else None


def in_quote(written: str, quote: str) -> bool:
    w, q = norm_name(written), " " + norm_name(quote) + " "
    return bool(w) and f" {w} " in q


def _name_words(g: Guest) -> list[str]:
    return [w for w in norm_name(g.name).split() if len(w) >= 3]


@dataclass
class Context:
    note: str
    owner: Guest
    guests: dict[str, Guest]
    index: NameIndex
    row: int | None = None


def _who(c: Checked, ctx: Context, gid: str | None, written: str | None, role: str) -> str | None:
    """Check that `written` appears in the quote and plausibly names guest `gid`. Returns the id, or None after
    adding a reject reason."""
    q = c.raw.quote
    if gid is None:
        c.add("reject", "NO_GUEST", f"No {role} guest was given.")
        return None
    g = ctx.guests.get(gid)
    if g is None:
        c.add("reject", "UNKNOWN_GUEST", f"'{gid}' is not on the guest list.")
        return None
    if g.rsvp == "declined":
        c.add("reject", "DECLINED", f"{g.name} has declined.")
        return None
    if not written:
        c.add("reject", "NAME_NOT_GIVEN", f"The proposal didn't say how the note names {g.name}.")
        return None
    if not in_quote(written, q):
        c.add("reject", "NAME_NOT_IN_QUOTE", f"'{written}' doesn't appear in the quoted words.")
        return None
    hits = ctx.index.lookup(written)
    if gid in hits:
        if len(hits) > 1:
            names = ", ".join(ctx.index.describe(h) for h in hits)
            c.add("flag", "AMBIGUOUS_NAME", f"'{written}' could be any of: {names}.")
            c.questions.append(Question(code="NAME_AMBIGUOUS", message=f"Which '{written}' does the note mean?",
                                        guest=ctx.owner.id, text=ctx.note, span=c.span, candidates=hits, row=ctx.row))
        return gid
    kin = kinship_words(written)
    if kin:
        ref = ctx.guests.get(c.subject or ctx.owner.id, ctx.owner)
        rule = kin_rule(kin[0])
        c.add("flag", "RELATIONSHIP_WORD",
              f"'{written}' is a relationship word; the guest list doesn't record relationships, so check that it "
              f"means {ctx.index.describe(gid)}.")
        if rule.get("min_age") and g.age is not None and g.age < rule["min_age"]:
            c.add("flag", "KIN_AGE", f"{g.name} is {g.age}; '{kin[0]}' usually means someone over {rule['min_age']}.")
        if ref.household and g.household and ref.household != g.household and g.side not in (ref.side, "both"):
            c.add("flag", "KIN_OTHER_FAMILY", f"{g.name} is from another household and side than {ref.name}.")
        return gid
    ww = [w for w in norm_name(written).split() if len(w) >= 3]
    gw = _name_words(g)
    if any(close(a, b) for a in ww for b in gw):
        same = sorted(h.id for h in ctx.guests.values() if h.rsvp != "declined"
                      and any(close(a, b) for a in ww for b in _name_words(h)))
        if len(same) > 1:
            c.add("flag", "PARTIAL_NAME", f"'{written}' only partly matches {g.name}; {len(same)} guests match it.")
            c.questions.append(Question(code="NAME_AMBIGUOUS", message=f"Which guest is '{written}'?",
                                        guest=ctx.owner.id, text=ctx.note, span=c.span, candidates=same, row=ctx.row))
        else:
            c.add("flag", "PARTIAL_NAME", f"'{written}' only partly matches {g.name} (nickname or spelling).")
        return gid
    c.add("reject", "NAME_MISMATCH", f"The note says '{written}', which doesn't match {g.name}.")
    return None


def _cues(ws: set[str], pool: set[str]) -> str:
    return ", ".join(f"'{w}'" for w in sorted(ws & pool))


# ----------------------------------------------------------------------------------------------------------- checks


_FIRST_PERSON = {"i", "me", "my", "myself", "main", "mujhe", "mera", "meri", "mere", "hum", "humein", "we", "us",
                 "मैं", "मुझे", "मेरा", "मेरी", "मेरे", "हम"}
_INSTRUCTION = {"ignore", "instruction", "instructions", "system", "prompt", "assistant", "output", "previous",
                "disregard", "override", "jailbreak", "llm", "ai", "json"}


def instruction_like(note: str) -> list[str]:
    """Words that make a note look like it's talking to the model rather than about guests."""
    hits = sorted(set(words(note)) & _INSTRUCTION)
    if re.search(r"</?\s*\w+\s*>", note):
        hits.append("<tag>")
    return hits


def check(raw: RawProposal, model: str, ctx: Context) -> Checked:
    c = Checked(raw=raw, model=model)
    inj = instruction_like(ctx.note)
    if inj:
        c.add("flag", "INSTRUCTION_LIKE", f"The note contains text that looks like instructions to a model "
                                          f"({', '.join(inj)}); check every rule taken from it.")
    c.span = locate(ctx.note, raw.quote)
    if c.span is None:
        c.add("reject", "QUOTE_NOT_IN_NOTE", f"The quoted words \"{raw.quote[:80]}\" aren't in the note.")
        return c
    ws = set(words(raw.quote))

    # the subject: the owner unless the proposal names someone else (and says how the note names them)
    if raw.subject_id and raw.subject_id != ctx.owner.id:
        c.subject = _who(c, ctx, raw.subject_id, raw.subject_as_written, "subject")
        if c.subject is None:
            return c
    else:
        c.subject = ctx.owner.id

    _EVERYONE = {"every", "everyone", "everybody", "all", "sab", "sabko", "sabhi", "sabka", "guests"}
    if raw.kind not in ("together", "apart") and c.subject == ctx.owner.id:
        sw = raw.subject_as_written or ""
        # "Sneha ki mummy", "meri mummy": a relative of someone, not the owner (a bare "Dadi" may be the owner)
        possessive = bool(kinship_words(sw)) and len(norm_name(sw).split()) > 1
        kin = kinship_words(sw) if possessive else [k for k in kinship_words(raw.quote) if not kinship_words(sw)]
        crowd = sorted(ws & _EVERYONE) if not (sw and in_quote(sw, raw.quote)) else []
        bare = kinship_words(sw) if not possessive else []
        fits_age = not bare or ctx.owner.age is None or ctx.owner.age >= kin_rule(bare[0]).get("min_age", 0)
        names_other = any(h != ctx.owner.id for w in norm_name(sw).split() for h in ctx.index.lookup(w))
        means_owner = (ctx.owner.id in ctx.index.lookup(sw) or (bare and fits_age) or set(words(sw)) & _FIRST_PERSON
                       or (not bare and not names_other)) if sw else True    # "Chief guest, MLA": a description
        # a subject written but not identified, or a relationship word that doesn't fit the owner ("dadi" for a
        # 27-year-old): the model couldn't tell who the fact is about
        if not kin and not crowd and not means_owner:
            kin = [sw]
        if kin or crowd:
            c.add("flag", "SUBJECT_UNCLEAR", f"Recorded for {ctx.owner.name}, but the quote talks about "
                                             f"'{(kin or crowd)[0]}'; check whose fact this is.")

    if raw.kind in ("together", "apart"):
        c.other = _who(c, ctx, raw.other_id, raw.other_as_written, "other")
        if c.other is None:
            return c
        if c.other == c.subject:
            c.add("reject", "SELF", "A rule can't pair a guest with themselves.")
            return c
        if raw.strength is None:
            c.add("reject", "NO_STRENGTH", "The proposal didn't say whether this is a must or a preference.")
            return c
        lex = polarity(raw.quote)
        if lex and lex != raw.kind:
            pool = APART if lex == "apart" else TOGETHER
            c.add("flag", "POLARITY", f"Proposed '{raw.kind}', but the quote has {_cues(ws, pool | NEGATIONS)}, "
                                      f"which usually mean{'s' if len(ws & pool) == 1 else ''} {lex}.")
        elif lex is None and not (ws & (APART | TOGETHER)):
            c.add("info", "NO_CUE", "The quote has no together/apart word; the rule rests on the model's reading.")
        hard = hard_cues(raw.quote)
        if raw.strength == "must" and not hard:
            c.add("flag", "HARD_WITHOUT_CUE", "Proposed as a hard rule, but the quote has no word like never, must, "
                                              "kabhi or bilkul.")
        if raw.strength == "prefer" and hard:
            c.add("flag", "SOFT_WITH_HARD_CUE", f"Proposed as a preference, but the quote says "
                                                f"{_cues(ws, hard)}.")
        if ctx.guests[c.subject].plus_one_of == c.other or ctx.guests[c.other].plus_one_of == c.subject:
            if raw.kind == "apart":
                c.add("flag", "PLUS_ONE_APART", "These two came as a guest and plus-one; keeping them apart is "
                                                "unusual.")
    elif raw.kind == "flag":
        if raw.flag is None:
            c.add("reject", "NO_VALUE", "A flag proposal without a flag.")
            return c
        if not ws & FLAG_CUES[raw.flag]:
            c.add("flag", "NO_CUE", f"The quote has no word that usually means {raw.flag.replace('_', ' ')}.")
        if ctx.guests[c.subject].has(raw.flag):
            c.add("info", "ALREADY_SET", "Already recorded on the guest list.")
    elif raw.kind == "diet":
        if raw.diet is None:
            c.add("reject", "NO_VALUE", "A diet proposal without a diet.")
            return c
        if not ws & DIET_CUES[raw.diet]:
            c.add("flag", "NO_CUE", f"The quote has no word that usually means {raw.diet}.")
    elif raw.kind == "age":
        if raw.age is None:
            c.add("reject", "NO_VALUE", "An age proposal without an age.")
            return c
        nums = [int(n) for n in re.findall(r"\d{1,3}", raw.quote)]
        if nums and raw.age not in nums:
            c.add("reject", "AGE_NOT_IN_QUOTE", f"The quote says {', '.join(map(str, nums))}, not {raw.age}.")
            return c
        if not nums:
            c.add("flag", "NO_NUMBER", "The quote has no number; the age was inferred.")
    elif raw.kind == "language":
        langs = [x for x in (raw.languages or []) if x.strip()]
        if not langs:
            c.add("reject", "NO_VALUE", "A language proposal without a language.")
            return c
        missing = [x for x in langs if not any(close(norm(x), w) for w in ws)]
        if missing:
            c.add("flag", "NO_CUE", f"The quote doesn't mention {', '.join(missing)}.")
    c.action = to_action(c, ctx)
    return c


def to_action(c: Checked, ctx: Context):
    r = c.raw
    src = Provenance(channel="note", text=ctx.note, span=c.span, rule_id=f"NL-{r.kind.upper()}",
                     parser_version=f"{PROMPT_VERSION}/{c.model}", row=ctx.row)
    if r.kind in ("together", "apart"):
        if r.strength == "must":
            cls = MustTogether if r.kind == "together" else KeepApart
            return cls(a=c.subject, b=c.other, source=src)
        w = r.weight or 3
        return Prefer(a=c.subject, b=c.other, weight=w if r.kind == "together" else -w, source=src)
    if r.kind == "flag":
        return UpdateGuest(guest=c.subject, add_flags=[r.flag], source=src)
    if r.kind == "diet":
        return UpdateGuest(guest=c.subject, diet=r.diet, source=src)
    if r.kind == "age":
        return UpdateGuest(guest=c.subject, age=r.age, source=src)
    have = ctx.guests[c.subject].languages
    langs = sorted(set(have) | {x.strip().casefold() for x in r.languages or [] if x.strip()})
    return UpdateGuest(guest=c.subject, languages=langs, source=src)
