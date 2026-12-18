"""A deterministic rule-based extractor. It is the fallback when no model is reachable, a second opinion the checks
compare against, and the baseline the eval measures the LLM against.

It works clause by clause: a clause that names a roster guest and has a together/apart cue word becomes a relation;
cue words for flags, diet, age and language become facts. It never resolves relationship words (nani, chachu): those
are left uncovered for the planner, since guessing who "nani" is would be a guess.
"""
from __future__ import annotations

import re

from ..resolve import norm_name
from .lexicon import DIET_CUES, FLAG_CUES, hard_cues, kinship_words, polarity, words
from .llm import Extraction
from .roster import close
from .schema import RawProposal

MODEL = "rules-1"
_CLAUSE = re.compile(r"[^.;!?\n।|]+")
_AGE = re.compile(r"\b(\d{1,3})\s*(?:yrs?|years?|saal|sal|y/?o|year[s]?\s+old)\b", re.I)
LANGUAGES = {"tamil", "telugu", "bengali", "bangla", "marathi", "gujarati", "punjabi", "kannada", "malayalam",
             "hindi", "english", "odia", "urdu", "konkani", "assamese", "sindhi", "marwari", "bhojpuri"}
_LANG_CUE = {"speak", "speaks", "speaking", "bolte", "bolti", "bolta", "bol", "language", "bhasha", "samajh",
             "samajhte", "samajhti", "understand", "understands", "only", "sirf"}
_STRONG = {"bahut", "very", "really", "definitely", "please", "pakka"}


class RuleExtractor:
    model = MODEL

    def extract(self, note: str, owner: dict, roster: list[dict]) -> Extraction:
        out: list[RawProposal] = []
        for m in _CLAUSE.finditer(note):
            clause = m.group(0).strip()
            if not clause:
                continue
            out += self._clause(clause, owner, roster)
        return Extraction(model=MODEL, proposals=out)

    def _mentions(self, clause: str, owner: dict, roster: list[dict]) -> list[tuple[str, str]]:
        """(guest id, words as written) for each roster guest named in the clause; exact full names first, then a
        unique first-name match (one typo allowed). Ambiguous first names are skipped."""
        cw = words(clause)
        norm_clause = " " + norm_name(clause) + " "
        found: list[tuple[str, str]] = []
        for r in roster:
            n = norm_name(r["name"])
            if n and f" {n} " in norm_clause and r["id"] != owner["id"]:
                found.append((r["id"], _as_written(clause, r["name"])))
        if found:
            return found
        by_first: dict[str, list[dict]] = {}
        for r in roster:
            n = norm_name(r["name"]).split()
            if n and r["id"] != owner["id"]:
                by_first.setdefault(n[0], []).append(r)
        for w in cw:
            hits = [r for f, rs in by_first.items() if close(f, w) for r in rs]
            if len(hits) == 1:
                found.append((hits[0]["id"], w))
        seen, uniq = set(), []
        for gid, w in found:
            if gid not in seen:
                seen.add(gid)
                uniq.append((gid, w))
        return uniq

    def _clause(self, clause: str, owner: dict, roster: list[dict]) -> list[RawProposal]:
        ws = set(words(clause))
        props: list[RawProposal] = []
        ment = self._mentions(clause, owner, roster)
        pol = polarity(clause)
        if ment and pol and not kinship_words(clause):
            hard = bool(hard_cues(clause))
            if len(ment) >= 2:                           # "keep Rohan and Priya apart": both named, owner not involved
                pairs = [(ment[0], ment[1])]
            else:
                pairs = [(None, ment[0])]
            for subj, (oid, ow) in pairs:
                props.append(RawProposal(
                    kind=pol, quote=clause, other_id=oid, other_as_written=ow,
                    subject_id=subj[0] if subj else None, subject_as_written=subj[1] if subj else None,
                    strength="must" if hard else "prefer",
                    weight=None if hard else (4 if ws & _STRONG else 3)))
        subject = ment[0] if len(ment) == 1 and not pol else None
        if kinship_words(clause) and subject is None and not ment:
            return props                                 # a fact about "nani": who that is stays the planner's call
        sid, sw = (subject if subject else (None, None))
        for flag, cues in FLAG_CUES.items():
            if flag == "vip":
                continue                                 # "guest", "special" are too common to mean VIP
            if ws & cues and _flag_ok(flag, ws):
                props.append(RawProposal(kind="flag", flag=flag, quote=clause, subject_id=sid,
                                         subject_as_written=sw))
        diet = ("jain" if ws & DIET_CUES["jain"] else "nonveg" if ("non" in ws and "veg" in ws) or
                ws & (DIET_CUES["nonveg"] - {"non"}) else "veg" if ws & DIET_CUES["veg"] else None)
        if diet:
            props.append(RawProposal(kind="diet", diet=diet, quote=clause, subject_id=sid, subject_as_written=sw))
        a = _AGE.search(clause)
        if a and int(a.group(1)) <= 120:
            props.append(RawProposal(kind="age", age=int(a.group(1)), quote=clause, subject_id=sid,
                                     subject_as_written=sw))
        langs = sorted(ws & LANGUAGES)
        if langs and ws & _LANG_CUE:
            props.append(RawProposal(kind="language", languages=langs, quote=clause, subject_id=sid,
                                     subject_as_written=sw))
        return props


def _flag_ok(flag: str, ws: set[str]) -> bool:
    """Cue words that are only meaningful in combination."""
    if flag == "wheelchair":
        return "wheelchair" in ws or "व्हीलचेयर" in ws or {"wheel", "chair"} <= ws
    if flag == "walker":
        return bool(ws & {"walker", "stick", "cane", "lathi", "छड़ी"}) or bool(ws & {"walk", "chal", "chalne",
                                                                                     "walking"} and ws & {
            "difficulty", "dikkat", "problem", "mushkil", "cannot", "can't", "nahi", "slowly", "dheere"})
    if flag == "pregnant":
        return bool(ws & {"pregnant", "expecting", "pregnancy", "garbhvati", "गर्भवती", "प्रेग्नेंट"})
    if flag == "infant":
        return bool(ws & {"baby", "infant", "newborn", "बेबी"}) or ("months" in ws or "mahine" in ws)
    return True


def _as_written(clause: str, name: str) -> str:
    """The clause's own spelling of a name, for the quote check."""
    m = re.search(r"\b" + r"\s+".join(re.escape(p) for p in name.split()) + r"\b", clause, re.I)
    return m.group(0) if m else name
