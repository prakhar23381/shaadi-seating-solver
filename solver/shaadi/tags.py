"""Exact tag syntax inside notes: no interpretation, so no guessing.

  #wheelchair #walker #health #infant #pregnant #vip     flags
  #age:84  #diet:jain  #lang:tamil                       attributes
  @with:Rohan          must sit together (hard)
  @apart:"Chachi (groom)"  keep apart (hard)
  @near:Name / @near:Name:4   prefer together (soft, default +3)
  @avoid:Name / @avoid:Name:2 prefer apart (soft, default -3)
  @pin:Z07             pin to a zone

Names with spaces need quotes. Text outside tags is left for the natural-language parser.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .actions import KeepApart, MustTogether, Pin, Prefer, UpdateGuest
from .model import Provenance
from .resolve import NameIndex, Question

PARSER_VERSION = "tags-1"

FLAG_TAGS = {"wheelchair": "wheelchair", "walker": "walker", "health": "health_sensitive",
             "health_sensitive": "health_sensitive", "infant": "infant", "baby": "infant", "pregnant": "pregnant",
             "vip": "vip"}
DIETS = {"veg": "veg", "jain": "jain", "nonveg": "nonveg", "non-veg": "nonveg"}

_TAG = re.compile(r'(?<![\w@#])#(?P<key>[a-z_\-]+)(?::(?P<val>[\w\-]+))?', re.I)
_REL = re.compile(r'(?<![\w@#])@(?P<key>with|apart|near|avoid|pin):(?:"(?P<q>[^"]+)"|(?P<v>[^\s:,;"]+))'
                  r'(?::(?P<w>[1-5]))?', re.I)


@dataclass
class TagResult:
    actions: list
    questions: list[Question]
    remainder: str                               # note text with tags removed (for the NL parser)


def parse_tags(note: str, owner: str, index: NameIndex, row: int | None = None) -> TagResult:
    actions: list = []
    questions: list[Question] = []
    spans: list[tuple[int, int]] = []

    def prov(m: re.Match) -> Provenance:
        return Provenance(channel="tag", text=note, span=(m.start(), m.end()), rule_id=f"TAG-{m.group('key').upper()}",
                          parser_version=PARSER_VERSION, row=row)

    def ask(code, msg, m, cands=()):
        questions.append(Question(code=code, message=msg, guest=owner, text=note, span=(m.start(), m.end()),
                                  candidates=list(cands), row=row))

    for m in _TAG.finditer(note):
        spans.append((m.start(), m.end()))
        key, val = m.group("key").lower(), m.group("val")
        if key in FLAG_TAGS and val is None:
            actions.append(UpdateGuest(guest=owner, add_flags=[FLAG_TAGS[key]], source=prov(m)))
        elif key == "age" and val and val.isdigit() and int(val) <= 120:
            actions.append(UpdateGuest(guest=owner, age=int(val), source=prov(m)))
        elif key == "diet" and val and val.lower() in DIETS:
            actions.append(UpdateGuest(guest=owner, diet=DIETS[val.lower()], source=prov(m)))
        elif key == "lang" and val:
            actions.append(UpdateGuest(guest=owner, languages=[val.lower()], source=prov(m)))
        else:
            ask("UNKNOWN_TAG", f"Unknown tag '{m.group(0)}'.", m)

    for m in _REL.finditer(note):
        spans.append((m.start(), m.end()))
        key = m.group("key").lower()
        ref = m.group("q") or m.group("v")
        if key == "pin":
            actions.append(Pin(guest=owner, zone=ref, source=prov(m)))
            continue
        hits = index.lookup(ref)
        if not hits:
            ask("NAME_NOT_FOUND", f"No guest called '{ref}'.", m)
            continue
        if len(hits) > 1:
            ask("NAME_AMBIGUOUS", f"Which '{ref}'? " + "; ".join(index.describe(h) for h in hits), m, hits)
            continue
        other = hits[0]
        if other == owner:
            ask("NAME_SELF", f"'{ref}' is this guest; a rule needs two people.", m)
            continue
        w = int(m.group("w")) if m.group("w") else 3
        if key == "with":
            actions.append(MustTogether(a=owner, b=other, source=prov(m)))
        elif key == "apart":
            actions.append(KeepApart(a=owner, b=other, source=prov(m)))
        elif key == "near":
            actions.append(Prefer(a=owner, b=other, weight=w, source=prov(m)))
        else:
            actions.append(Prefer(a=owner, b=other, weight=-w, source=prov(m)))

    remainder = note
    for a, b in sorted(spans, reverse=True):
        remainder = remainder[:a] + " " + remainder[b:]
    return TagResult(actions=actions, questions=questions, remainder=" ".join(remainder.split()))
