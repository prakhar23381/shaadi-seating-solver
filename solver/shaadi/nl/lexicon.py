"""Small, tested word lists used by the deterministic checks (and the rule-based baseline extractor).

They don't try to understand a note. They only answer narrow questions: does this quote contain a word that usually
means "apart" or "together"? Is this a kinship word, and what would make a guest a plausible match for it?
"""
from __future__ import annotations

import re
import unicodedata

# Words that usually mean "keep apart" (English, romanised Hindi/Hinglish, Devanagari).
APART = {
    "apart", "away", "avoid", "separate", "separately", "far", "never", "without", "fight", "fighting", "feud",
    "argue", "argument", "awkward", "ex", "door", "dur", "alag", "jhagda", "jhagra", "jhagde", "panga", "ladai",
    "ladaai", "naraz", "naraaz", "dushmani", "katti",
    "दूर", "अलग", "मत", "नहीं", "ना", "झगड़ा", "लड़ाई", "नाराज़", "नाराज",
}
# Negations: alone they mean "apart" in a seating note ("Rohan ke saath nahi"); next to a together-word they flip it.
NEGATIONS = {"not", "dont", "don't", "doesnt", "doesn't", "shouldnt", "shouldn't", "wont", "won't", "never", "no",
             "cannot", "can't", "cant", "mat", "nahi", "nahin", "nai", "मत", "नहीं", "ना"}
APART |= NEGATIONS
# A bare "na" is usually a tag ("bithao na" = "do seat them, ok?"), so it counts only right before a seating verb.
_NA_VERB = re.compile(r"\b(?:na|naa)\s+(?:bith|baith|rakh|bitha)\w*")

# Words that usually mean "together".
TOGETHER = {
    "with", "near", "next", "beside", "together", "close", "same", "join", "joins", "alongside", "sit",
    "saath", "sath", "paas", "bagal", "milke", "milkar", "साथ", "पास", "बगल", "मिलकर",
}
# Words that make a rule hard ("never", "must") rather than a preference.
HARD = {"never", "must", "absolutely", "strictly", "under", "bilkul", "kabhi", "zaroor", "hamesha", "किसी", "कभी",
        "बिल्कुल", "ज़रूर", "जरूर"}

# Flag cues: a flag proposed from a quote with none of these words is flagged for review.
FLAG_CUES = {
    "wheelchair": {"wheelchair", "wheel", "chair", "व्हीलचेयर"},
    "walker": {"walker", "stick", "cane", "lathi", "chal", "walk", "walking", "chalne", "चल", "छड़ी"},
    "health_sensitive": {"cold", "thand", "thandi", "thandak", "asthma", "heart", "bp", "sugar", "diabetic", "sick",
                         "bimar", "beemar", "surgery", "operation", "ठंड", "बीमार", "दमा", "health", "chest",
                         "fever", "weak", "kamzor"},
    "infant": {"baby", "infant", "baccha", "bachcha", "bacchi", "bachchi", "months", "mahine", "newborn", "गोद",
               "बच्चा", "बच्ची", "बेबी"},
    "pregnant": {"pregnant", "expecting", "pregnancy", "garbhvati", "pet", "गर्भवती", "प्रेग्नेंट"},
    "vip": {"vip", "chief", "guest", "minister", "mla", "boss", "important", "khaas", "special"},
}
DIET_CUES = {
    "veg": {"veg", "vegetarian", "shakahari", "शाकाहारी", "sattvic"},
    "jain": {"jain", "जैन"},
    "nonveg": {"nonveg", "non-veg", "non", "chicken", "mutton", "meat", "fish", "मांसाहारी"},
}

# Kinship words -> what a matching guest should look like. "older": typically older than the note's owner;
# "min_age": a floor when ages are known. Sides can't be checked from the word alone (nani is from the mother's
# side, which the guest list doesn't record), so only age is checked; every kinship match is still flagged.
KINSHIP = {
    # grandparents
    "nani": {"min_age": 55}, "nana": {"min_age": 55}, "dadi": {"min_age": 55}, "dada": {"min_age": 55},
    "nanaji": {"min_age": 55}, "naniji": {"min_age": 55}, "dadaji": {"min_age": 55}, "dadiji": {"min_age": 55},
    "grandma": {"min_age": 55}, "grandpa": {"min_age": 55}, "grandmother": {"min_age": 55},
    "grandfather": {"min_age": 55}, "नानी": {"min_age": 55}, "दादी": {"min_age": 55}, "नाना": {"min_age": 55},
    "दादा": {"min_age": 55},
    # parents' siblings and their spouses
    "chacha": {"min_age": 25}, "chachi": {"min_age": 25}, "chachu": {"min_age": 25}, "tau": {"min_age": 25},
    "tauji": {"min_age": 25}, "tai": {"min_age": 25}, "taiji": {"min_age": 25}, "mama": {"min_age": 25},
    "mami": {"min_age": 25}, "mamaji": {"min_age": 25}, "mausi": {"min_age": 25}, "masi": {"min_age": 25},
    "mausa": {"min_age": 25}, "mausaji": {"min_age": 25}, "bua": {"min_age": 25}, "buaji": {"min_age": 25},
    "phupha": {"min_age": 25}, "fufa": {"min_age": 25}, "phuphaji": {"min_age": 25}, "uncle": {"min_age": 25},
    "aunty": {"min_age": 25}, "auntie": {"min_age": 25}, "aunt": {"min_age": 25}, "चाचा": {"min_age": 25},
    "चाची": {"min_age": 25}, "मामा": {"min_age": 25}, "मामी": {"min_age": 25}, "मौसी": {"min_age": 25},
    "बुआ": {"min_age": 25}, "ताऊ": {"min_age": 25}, "ताई": {"min_age": 25},
    # parents
    "papa": {"min_age": 30}, "mummy": {"min_age": 30}, "mom": {"min_age": 30}, "dad": {"min_age": 30},
    "maa": {"min_age": 30}, "mother": {"min_age": 30}, "father": {"min_age": 30}, "pitaji": {"min_age": 30},
    "मां": {"min_age": 30}, "माँ": {"min_age": 30}, "पापा": {"min_age": 30},
    # same generation and below (no age floor)
    "bhai": {}, "bhaiya": {}, "bhaiyya": {}, "didi": {}, "behen": {}, "bahen": {}, "sister": {}, "brother": {},
    "cousin": {}, "bhabhi": {}, "jiju": {}, "jija": {}, "saali": {}, "devar": {}, "nanad": {}, "beta": {},
    "beti": {}, "bahu": {}, "damaad": {}, "wife": {}, "husband": {}, "pati": {}, "patni": {}, "son": {},
    "daughter": {}, "saas": {"min_age": 40}, "saasu": {"min_age": 40}, "sasur": {"min_age": 40},
    "bhatija": {}, "bhatiji": {}, "bhanja": {}, "bhanji": {}, "friend": {}, "dost": {},
    "भाई": {}, "दीदी": {}, "बहन": {}, "भाभी": {}, "बेटा": {}, "बेटी": {}, "बहू": {}, "दोस्त": {},
}

_WORD = re.compile(r"[\wऀ-ॿ']+", re.UNICODE)


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def words(s: str) -> list[str]:
    """Lower-cased word tokens; Devanagari kept intact; possessive 's dropped."""
    out = []
    for w in _WORD.findall(norm(s)):
        w = w.removesuffix("'s").strip("'")
        if w:
            out.append(w)
    return out


# "don't mind", "no problem", "koi dikkat nahi": a negation that softens rather than separates.
_SOFTENED = {"mind", "problem", "issue", "dikkat", "pareshani", "fine", "theek", "okay", "ok"}
_TOGETHER_PHRASE = re.compile(r"\b(?:ek|same)\s+(?:hi\s+)?table\b|\bek\s+saath\b")
_HARD_KABHI = re.compile(r"\bkabhi\s+(?:bhi\s+)?(?:mat|nahi|nahin|na)\b|कभी\s+(?:भी\s+)?(?:मत|नहीं)")


def polarity(quote: str) -> str | None:
    """'apart', 'together', or None (no cue, mixed cues, or a double negative: can't tell)."""
    ws = set(words(quote))
    nq = norm(quote)
    if _NA_VERB.search(nq):
        ws.add("nahi")
    if _TOGETHER_PHRASE.search(nq):
        ws.add("together")
    neg = ws & NEGATIONS
    if neg and ws & _SOFTENED:
        return None
    if neg and ws & {"door", "dur", "alag", "away", "apart", "दूर", "अलग", "separate"}:
        return None                                      # "door mat rakhna" = don't keep apart: a double negative
    a, t = bool(ws & APART), bool(ws & TOGETHER)
    if a and not t:
        return "apart"
    if t and not a:
        return "together"
    if a and t:
        # "saath mat bithana", "not with", "door rakhna, saath nahi": a negation or an apart-word next to a
        # together-word still means apart; "near ... fight" without a negation can't be told.
        strong = NEGATIONS | {"door", "dur", "alag", "away", "apart", "avoid", "दूर", "अलग", "separate"}
        return "apart" if ws & strong else None
    return None


def hard_cues(quote: str) -> set[str]:
    """Words that make a rule a must. "kabhi" alone means "sometimes"; only "kabhi mat / kabhi nahi" is hard."""
    ws = set(words(quote)) & HARD
    if ws & {"kabhi", "कभी"} and not _HARD_KABHI.search(norm(quote)):
        ws -= {"kabhi", "कभी"}
    return ws


def kinship_words(s: str) -> list[str]:
    return [w for w in words(s) if w in KINSHIP or w.removesuffix("ji") in KINSHIP]


def kin_rule(word: str) -> dict:
    return KINSHIP.get(word) or KINSHIP.get(word.removesuffix("ji")) or {}
