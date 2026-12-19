"""Writes the sample guest sheets offered on the Guests step (web/public/samples/*.csv).

Seeded, so the files are reproducible: `.venv/bin/python scripts/make_samples.py`. Every note names guests that are
on the same sheet. The hand-typed sheet has two broken rows on purpose, to show row-level import errors.
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "web" / "public" / "samples"
COLS = ["name", "side", "household", "age", "rsvp", "wheelchair", "walker", "health", "diet", "languages", "vip",
        "plus one of", "notes"]

NORTH_M = ["Rakesh", "Suresh", "Anil", "Vijay", "Rohit", "Amit", "Manoj", "Deepak", "Sanjay", "Ajay", "Karan", "Varun",
           "Nikhil", "Arjun", "Kabir", "Ishaan", "Yash", "Mohit", "Gaurav", "Harish", "Naresh", "Pankaj", "Ravi"]
NORTH_F = ["Sunita", "Anita", "Neha", "Pooja", "Priya", "Kavita", "Meena", "Rekha", "Shalini", "Ritu", "Simran",
           "Anjali", "Divya", "Tanvi", "Aarti", "Nisha", "Payal", "Swati", "Komal", "Seema", "Usha", "Geeta"]
ELDER_M = ["Ramesh", "Om Prakash", "Shyam Lal", "Krishan", "Mohan Lal", "Hari Om", "Satish", "Jagdish"]
ELDER_F = ["Kamla Devi", "Savitri", "Shanti", "Pushpa", "Sarla", "Kaushalya", "Vimla", "Santosh"]
TAMIL_M = ["Venkatesh", "Srinivasan", "Ramanathan", "Karthik", "Arvind", "Balaji", "Sundar", "Ganesh"]
TAMIL_F = ["Lakshmi", "Meenakshi", "Padma", "Kavya", "Revathi", "Sowmya", "Janaki", "Vidya"]
BENG_M = ["Subhash", "Arindam", "Sourav", "Debashish", "Partha", "Rahul", "Anirban", "Tapan"]
BENG_F = ["Mitali", "Sharmila", "Rituparna", "Moumita", "Sudeshna", "Ananya", "Gargi", "Tanushree"]


class Sheet:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.rows: list[dict] = []
        self.names: set[str] = set()

    def person(self, first: list[str], surname: str, **kw) -> dict:
        for _ in range(50):
            name = f"{self.rng.choice(first)} {surname}"
            if name not in self.names:
                break
        else:
            name = f"{self.rng.choice(first)} {surname} {len(self.rows)}"
        self.names.add(name)
        row = {c: "" for c in COLS} | {"name": name, "rsvp": "yes"} | kw
        self.rows.append(row)
        return row

    def family(self, side: str, surname: str, household: str, *, size: int, langs: str, diet: str,
               pools: tuple[list[str], list[str]], elders: int = 0, elder_pools=(ELDER_M, ELDER_F),
               frail: float = 0.4) -> list[dict]:
        rng, out = self.rng, []
        for k in range(elders):
            r = self.person(elder_pools[k % 2], surname, side=side, household=f"{surname} elders",
                            age=str(rng.randint(72, 91)), diet=diet, languages=langs.split(",")[0])
            if rng.random() < frail:
                r[rng.choice(["wheelchair", "walker", "walker", "health"])] = "yes"
            out.append(r)
        for k in range(size):
            kid = k >= 2 and rng.random() < 0.3
            age = rng.randint(4, 16) if kid else rng.randint(24, 64)
            r = self.person(pools[k % 2], surname, side=side, household=household, age=str(age),
                            diet="" if kid else (diet if rng.random() < 0.8 else rng.choice(["veg", "nonveg"])),
                            languages=langs)
            out.append(r)
        return out

    def write(self, fname: str, cols: list[str] | None = None, header: list[str] | None = None) -> int:
        OUT.mkdir(parents=True, exist_ok=True)
        cols = cols or COLS
        with open(OUT / fname, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header or cols)
            for r in self.rows:
                w.writerow([r.get(c, "") for c in cols])
        return len(self.rows)


def small() -> Sheet:
    """A 50-guest Delhi wedding: the quickest end-to-end run."""
    s = Sheet(11)
    b = s.family("bride", "Sharma", "Sharma 1", size=8, langs="hindi,english", diet="veg", pools=(NORTH_M, NORTH_F),
                 elders=2)
    s.family("bride", "Sharma", "Sharma 2", size=6, langs="hindi", diet="veg", pools=(NORTH_M, NORTH_F))
    s.family("bride", "Malhotra", "Malhotra", size=6, langs="hindi,punjabi", diet="nonveg", pools=(NORTH_M, NORTH_F))
    g = s.family("groom", "Gupta", "Gupta 1", size=8, langs="hindi,english", diet="veg", pools=(NORTH_M, NORTH_F),
                 elders=2)
    s.family("groom", "Gupta", "Gupta 2", size=6, langs="hindi", diet="veg", pools=(NORTH_M, NORTH_F))
    for _ in range(6):
        s.person(NORTH_M + NORTH_F, s.rng.choice(["Kapoor", "Mehta", "Bansal"]), side="both", household="College friends",
                 age=str(s.rng.randint(25, 29)), diet=s.rng.choice(["veg", "nonveg"]), languages="english,hindi")
    s.person(NORTH_F, "Arora", side="both", household="College friends", age="27", rsvp="maybe", languages="english")
    s.person(NORTH_M, "Sethi", side="groom", household="Office", age="31", rsvp="no", languages="english")
    b[3]["notes"] = f"{b[3]['name'].split()[0]} ko {g[4]['name']} se door rakhna"
    g[2]["notes"] = f"{g[2]['name'].split()[0]} and {b[4]['name']} are old friends, seat them together"
    b[0]["vip"] = g[0]["vip"] = "yes"
    return s


def elders() -> Sheet:
    """A Tamil-Bengali wedding with many elders: access needs, Jain food and three languages."""
    s = Sheet(22)
    t = s.family("bride", "Iyer", "Iyer 1", size=10, langs="tamil,english", diet="veg", pools=(TAMIL_M, TAMIL_F),
                 elders=6, elder_pools=(TAMIL_M, TAMIL_F), frail=0.7)
    s.family("bride", "Iyer", "Iyer 2", size=8, langs="tamil", diet="veg", pools=(TAMIL_M, TAMIL_F), elders=3,
             elder_pools=(TAMIL_M, TAMIL_F), frail=0.7)
    s.family("bride", "Raghavan", "Raghavan", size=8, langs="tamil,english", diet="veg", pools=(TAMIL_M, TAMIL_F),
             elders=2, elder_pools=(TAMIL_M, TAMIL_F))
    bg = s.family("groom", "Banerjee", "Banerjee 1", size=10, langs="bengali,english", diet="nonveg",
                  pools=(BENG_M, BENG_F), elders=6, elder_pools=(BENG_M, BENG_F), frail=0.7)
    s.family("groom", "Banerjee", "Banerjee 2", size=8, langs="bengali", diet="nonveg", pools=(BENG_M, BENG_F),
             elders=2, elder_pools=(BENG_M, BENG_F))
    s.family("groom", "Jain", "Jain (family friends)", size=8, langs="hindi,english", diet="jain",
             pools=(NORTH_M, NORTH_F), elders=2)
    for _ in range(10):
        s.person(TAMIL_M + BENG_F + NORTH_M, s.rng.choice(["Nair", "Rao", "Das", "Sen"]), side="both",
                 household="Work friends", age=str(s.rng.randint(26, 34)), diet=s.rng.choice(["veg", "nonveg"]),
                 languages="english")
    t[0]["vip"] = bg[0]["vip"] = "yes"
    t[0]["notes"] = f"{t[0]['name']} needs to be near the stage, she cannot hear well"
    bg[1]["notes"] = f"{bg[1]['name']} only speaks Bengali, seat with {bg[0]['name']}"
    return s


def feud() -> Sheet:
    """95 guests and a family feud: lots of notes to read, confirm or reject."""
    s = Sheet(33)
    k1 = s.family("groom", "Khanna", "Khanna 1", size=10, langs="hindi,punjabi", diet="nonveg",
                  pools=(NORTH_M, NORTH_F), elders=2)
    k2 = s.family("groom", "Khanna", "Khanna 2", size=10, langs="hindi,punjabi", diet="nonveg",
                  pools=(NORTH_M, NORTH_F), elders=2)
    s.family("groom", "Bedi", "Bedi", size=8, langs="punjabi,hindi", diet="nonveg", pools=(NORTH_M, NORTH_F))
    a1 = s.family("bride", "Agarwal", "Agarwal 1", size=10, langs="hindi", diet="veg", pools=(NORTH_M, NORTH_F),
                  elders=2)
    a2 = s.family("bride", "Agarwal", "Agarwal 2", size=10, langs="hindi", diet="veg", pools=(NORTH_M, NORTH_F),
                  elders=2)
    s.family("bride", "Goel", "Goel", size=8, langs="hindi", diet="veg", pools=(NORTH_M, NORTH_F), elders=1)
    fr = []
    for _ in range(24):
        fr.append(s.person(NORTH_M + NORTH_F, s.rng.choice(["Chopra", "Saxena", "Verma", "Jindal", "Bhatia"]),
                           side=s.rng.choice(["bride", "groom", "both"]), household="Friends",
                           age=str(s.rng.randint(24, 33)), diet=s.rng.choice(["veg", "nonveg"]),
                           languages="english,hindi"))
    for r in fr[:5]:
        p = s.person(NORTH_M + NORTH_F, s.rng.choice(["Kohli", "Anand", "Suri"]), side=r["side"],
                     household="Friends", age=str(s.rng.randint(24, 33)), languages="english")
        p["plus one of"] = r["name"]
    first = lambda r: r["name"].split()[0]  # noqa: E731
    k1[2]["notes"] = f"{first(k1[2])} aur {k2[3]['name']} ki property ko lekar ladai hai, alag table pe rakhna"
    k2[3]["notes"] = f"keep {first(k2[3])} away from {k1[2]['name']}"
    a1[3]["notes"] = f"{first(a1[3])} ko {a2[4]['name']} ke paas mat bithana"
    a2[2]["notes"] = f"{first(a2[2])} {a1[2]['name']} ki behen hai, saath mein bithao"
    k1[4]["notes"] = f"{first(k1[4])} and {fr[0]['name']} were college roommates, together please"
    fr[3]["notes"] = f"{first(fr[3])} just broke up with {fr[6]['name']}, not the same table"
    a1[0]["notes"] = f"{first(a1[0])} ji ko stage ke saamne rakhna"
    k2[0]["notes"] = f"{first(k2[0])} ji {a1[0]['name']} ke saath baithna chahte hain"
    a2[0]["notes"] = f"{first(a2[0])} ji ko DJ se door rakhna, sugar ki problem hai"
    k1[0]["vip"] = a1[0]["vip"] = "yes"
    return s


HINDI_COLS = ["name", "side", "household", "age", "rsvp", "walker", "diet", "languages", "notes"]
HINDI_HEAD = ["Naam", "Paksh", "Parivar", "Umar", "Coming", "Stick", "Khana", "Bhasha", "Remarks"]


def hinglish() -> Sheet:
    """A hand-typed sheet: Hindi headers, mixed values, and two broken rows."""
    s = Sheet(44)
    yes = ["haan", "yes", "Y", "aayenge", "coming"]
    side_b, side_g = ["ladki", "bride", "Dulhan"], ["ladka", "groom", "Dulha"]
    for surname, fam, side, n in [("Yadav", "Yadav parivar", side_b, 12), ("Mishra", "Mishra ji", side_b, 10),
                                  ("Tiwari", "Tiwari", side_g, 12), ("Pandey", "Pandey ghar", side_g, 10),
                                  ("Singh", "Mohalla", ["dono", "common", "both"], 10)]:
        for k in range(n):
            elder = k < 2
            age = s.rng.randint(70, 88) if elder else s.rng.randint(8, 60)
            s.person((ELDER_M, ELDER_F)[k % 2] if elder else (NORTH_M, NORTH_F)[k % 2], surname,
                     side=s.rng.choice(side), household=fam,
                     age=s.rng.choice([str(age), f"{age} saal", f"{age} yrs"]),
                     rsvp=s.rng.choice(yes) if s.rng.random() > 0.1 else s.rng.choice(["shayad", "nahi", "?"]),
                     walker="haan" if elder and s.rng.random() < 0.5 else s.rng.choice(["", "nahi", "-"]),
                     diet=s.rng.choice(["veg", "shakahari", "Veg", "non-veg", "jain"]),
                     languages=s.rng.choice(["hindi", "hindi/bhojpuri", "hindi, english"]))
    s.rows[2]["notes"] = f"{s.rows[2]['name'].split()[0]} ko {s.rows[30]['name']} ke saath bithana"
    s.rows[14]["notes"] = f"{s.rows[14]['name'].split()[0]} aur {s.rows[40]['name']} mein baat-cheet band hai"
    s.rows[20]["age"] = "pachas"           # broken on purpose: age is not a number
    s.rows[33]["side"] = "mama ji"         # broken on purpose: side is not bride/groom/both
    return s


def reception() -> Sheet:
    """A 300-guest reception: the size test, with VIPs, plus-ones and a few maybes."""
    s = Sheet(55)
    fams = [("Mehta", "bride"), ("Shah", "bride"), ("Desai", "bride"), ("Patel", "bride"), ("Joshi", "bride"),
            ("Kapoor", "groom"), ("Sinha", "groom"), ("Chauhan", "groom"), ("Rathore", "groom"), ("Bhatt", "groom")]
    for i, (sur, side) in enumerate(fams):
        for h in range(2):
            s.family(side, sur, f"{sur} {h + 1}", size=s.rng.randint(9, 12),
                     langs="gujarati,hindi" if side == "bride" else "hindi,english",
                     diet="veg" if side == "bride" else s.rng.choice(["veg", "nonveg"]),
                     pools=(NORTH_M, NORTH_F), elders=2 if h == 0 else 0)
    while len(s.rows) < 270:
        s.person(NORTH_M + NORTH_F + TAMIL_F + BENG_M, s.rng.choice(["Iyer", "Sen", "Kaur", "Thomas", "Reddy"]),
                 side=s.rng.choice(["bride", "groom", "both"]),
                 household=s.rng.choice(["Office (bride)", "Office (groom)", "School friends", "Neighbours"]),
                 age=str(s.rng.randint(23, 55)), diet=s.rng.choice(["veg", "nonveg"]), languages="english,hindi",
                 rsvp=s.rng.choice(["yes"] * 9 + ["maybe"]))
    hosts = s.rng.sample(s.rows[200:], 30)
    for h in hosts:
        p = s.person(NORTH_M + NORTH_F, s.rng.choice(["Anand", "Suri", "Ghosh"]), side=h["side"],
                     household=h["household"], age=str(s.rng.randint(24, 40)), languages="english")
        p["plus one of"] = h["name"]
    for r in s.rng.sample(s.rows, 8):
        r["vip"] = "yes"
    return s


if __name__ == "__main__":
    for fname, make, *fmt in [("small-delhi-wedding.csv", small), ("elders-and-access.csv", elders),
                              ("family-feud-notes.csv", feud),
                              ("hand-typed-hinglish.csv", hinglish, HINDI_COLS, HINDI_HEAD),
                              ("big-reception.csv", reception)]:
        print(fname, make().write(fname, *fmt), "rows")
