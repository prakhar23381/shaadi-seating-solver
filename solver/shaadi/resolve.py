"""Match a written name to a guest. Exact matching only (after normalisation); anything else becomes a question.

Kinship terms (Chachu, Bua, ...) are added by the natural-language parser in Phase 5.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from pydantic import BaseModel, Field

from .model import Guest

HONORIFICS = {"ji", "jee", "sahab", "saheb", "shri", "shree", "smt", "srimati", "mr", "mrs", "ms", "dr", "sri"}
_QUAL = re.compile(r"\(([^)]*)\)\s*$")


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    s = re.sub(r"[^\w\s]", " ", s)
    words = [w for w in s.split() if w not in HONORIFICS]
    return " ".join(words)


class Question(BaseModel):
    """Something the planner must answer before a rule can be applied. Nothing is guessed."""

    code: str                                     # NAME_NOT_FOUND, NAME_AMBIGUOUS, UNREADABLE
    message: str
    guest: str | None = None                      # whose note raised it
    text: str = ""
    span: tuple[int, int] | None = None
    candidates: list[str] = Field(default_factory=list)
    row: int | None = None


class NameIndex:
    def __init__(self, guests: list[Guest]):
        self.guests = {g.id: g for g in guests}
        self.by_full: dict[str, list[str]] = defaultdict(list)
        self.by_first: dict[str, list[str]] = defaultdict(list)
        for g in guests:
            n = norm_name(g.name)
            self.by_full[n].append(g.id)
            if n:
                self.by_first[n.split()[0]].append(g.id)

    def lookup(self, ref: str) -> list[str]:
        """All guests a reference could mean. A trailing '(qualifier)' narrows by side, household or id."""
        ref = ref.strip().strip('"').strip()
        if ref in self.guests:
            return [ref]
        qual = None
        m = _QUAL.search(ref)
        if m:
            qual = norm_name(m.group(1))
            ref = ref[: m.start()].strip()
        n = norm_name(ref)
        hits = list(self.by_full.get(n, []))
        if not hits and len(n.split()) == 1:
            hits = list(self.by_first.get(n, []))
        if qual:
            def ok(gid: str) -> bool:
                g = self.guests[gid]
                if g.side in qual.split():                       # "(groom)", "(groom side)"
                    return True
                if g.household is not None and norm_name(g.household) == qual:
                    return True
                return norm_name(g.id) == qual
            hits = [h for h in hits if ok(h)]
        return sorted(set(hits))

    def describe(self, gid: str) -> str:
        g = self.guests[gid]
        bits = [g.side]
        if g.household:
            bits.append(g.household)
        if g.age is not None:
            bits.append(str(g.age))
        return f"{g.name} ({', '.join(bits)})"
