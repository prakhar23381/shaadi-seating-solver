"""The roster an extractor sees: id, name, side, household only (no flags, ages, phones or other notes).

For a big wedding the roster is narrowed to guests the note could plausibly mean, so the prompt stays small: the
owner's household, guests whose name words appear in the note (allowing one typo), and, when the note uses a
relationship word, the owner's side.
"""
from __future__ import annotations

from ..model import Guest
from ..resolve import norm_name
from .lexicon import kinship_words, words

FULL_ROSTER_MAX = 250


def entry(g: Guest) -> dict:
    return {"id": g.id, "name": g.name, "side": g.side, "household": g.household}


def close(a: str, b: str) -> bool:
    """Equal, or one edit apart (for words of 4+ letters)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) == len(b):
            i += 1
        j += 1
    return edits + (len(b) - j) + (len(a) - i) <= 1


def name_mentioned(g: Guest, note_words: set[str]) -> bool:
    gw = [w for w in norm_name(g.name).split() if len(w) >= 3]
    return any(close(w, n) for w in gw for n in note_words)


def build_roster(guests: list[Guest], owner: Guest, note: str, limit: int = FULL_ROSTER_MAX) -> list[dict]:
    live = [g for g in guests if g.rsvp != "declined"]
    if len(live) <= limit:
        return [entry(g) for g in sorted(live, key=lambda g: g.id)]
    nw = set(words(note))
    keep = {owner.id}
    for g in live:
        if owner.household and g.household == owner.household:
            keep.add(g.id)
        elif name_mentioned(g, nw):
            keep.add(g.id)
    if kinship_words(note):
        for g in live:
            if g.side in (owner.side, "both") and len(keep) < limit:
                keep.add(g.id)
    return [entry(g) for g in sorted(live, key=lambda g: g.id) if g.id in keep][:limit]
