"""Guest sheet import (CSV or XLSX) with errors that name the row.

Column names are matched case-insensitively against English and Hinglish aliases. Every cell is parsed strictly:
anything unclear is reported with its row number, never guessed.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field

from .actions import MustTogether
from .model import Guest, Provenance, clean_text
from .preprocess import Issue
from .resolve import NameIndex, Question, norm_name
from .tags import parse_tags

ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "guest id", "guest_id"),
    "name": ("name", "guest", "guest name", "full name", "naam"),
    "side": ("side", "paksh", "bride/groom"),
    "household": ("household", "family", "parivar", "group", "ghar"),
    "age": ("age", "umar", "umr", "umra"),
    "phone": ("phone", "mobile", "contact", "phone number", "number"),
    "rsvp": ("rsvp", "status", "coming", "attending"),
    "wheelchair": ("wheelchair",),
    "walker": ("walker", "walking stick", "stick"),
    "health": ("health", "health sensitive", "health_sensitive", "medical"),
    "infant": ("infant", "baby", "lap baby"),
    "pregnant": ("pregnant",),
    "vip": ("vip",),
    "diet": ("diet", "food", "khana", "meal"),
    "languages": ("languages", "language", "bhasha"),
    "plus_one_of": ("plus one of", "plus_one_of", "+1 of", "plus one"),
    "zone": ("zone", "table", "pin", "pinned zone", "pinned table"),
    "tags": ("tags", "labels"),
    "notes": ("notes", "note", "remarks", "comments", "comment"),
}
FLAG_COLUMNS = {"wheelchair": "wheelchair", "walker": "walker", "health": "health_sensitive", "infant": "infant",
                "pregnant": "pregnant", "vip": "vip"}
TRUE = {"y", "yes", "true", "1", "x", "✓", "✔", "haan", "han", "ha", "hai"}
FALSE = {"", "n", "no", "false", "0", "nahi", "nahin", "na", "-"}
SIDES = {"bride": "bride", "ladki": "bride", "girl": "bride", "dulhan": "bride", "bride side": "bride",
         "groom": "groom", "ladka": "groom", "boy": "groom", "dulha": "groom", "groom side": "groom",
         "both": "both", "common": "both", "dono": "both", "": "both"}
RSVPS = {"yes": "confirmed", "y": "confirmed", "confirmed": "confirmed", "coming": "confirmed", "haan": "confirmed",
         "attending": "confirmed", "aa rahe": "confirmed", "aayenge": "confirmed",
         "no": "declined", "n": "declined", "declined": "declined", "not coming": "declined", "nahi": "declined",
         "maybe": "maybe", "shayad": "maybe", "tentative": "maybe",
         "": "pending", "pending": "pending", "?": "pending", "unknown": "pending"}
DIETS = {"veg": "veg", "vegetarian": "veg", "shakahari": "veg", "jain": "jain",
         "nonveg": "nonveg", "non-veg": "nonveg", "non veg": "nonveg", "non-vegetarian": "nonveg", "": None}
_AGE = re.compile(r"^\s*(\d{1,3})\s*(?:yrs?|years?|saal|sal|y)?\s*\.?\s*$", re.I)


@dataclass
class ImportResult:
    guests: list[Guest] = field(default_factory=list)
    actions: list = field(default_factory=list)          # proposed: need confirmation before applying
    issues: list[Issue] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    unparsed_notes: dict[str, str] = field(default_factory=dict)   # guest id -> free text for the NL parser

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]


def _rows_from_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    return [list(r) for r in csv.reader(io.StringIO(text))]


def _rows_from_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True)
    ws = wb.worksheets[0]
    fill: dict[tuple[int, int], object] = {}
    for rng in ws.merged_cells.ranges:                  # merged cells: every cell gets the top-left value
        v = ws.cell(rng.min_row, rng.min_col).value
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                fill[(r, c)] = v
    rows = []
    for r in range(1, ws.max_row + 1):
        row = []
        for c in range(1, ws.max_column + 1):
            v = fill.get((r, c), ws.cell(r, c).value)
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            row.append("" if v is None else str(v))
        rows.append(row)
    return rows


def read_rows(data: bytes, filename: str) -> list[list[str]]:
    return _rows_from_xlsx(data) if filename.lower().endswith((".xlsx", ".xlsm")) else _rows_from_csv(data)


def _header_map(header: list[str]) -> tuple[dict[str, int], list[str]]:
    lookup = {alias: key for key, aliases in ALIASES.items() for alias in aliases}
    cols: dict[str, int] = {}
    unknown = []
    for i, h in enumerate(header):
        k = " ".join(h.replace("_", " ").strip().casefold().split())
        key = lookup.get(k) or lookup.get(k.replace(" ", "_"))
        if key and key not in cols:
            cols[key] = i
        elif h.strip():
            unknown.append(h.strip())
    return cols, unknown


def _auto_id(name: str, household: str | None, side: str, age: int | None) -> str:
    raw = f"{norm_name(name)}|{norm_name(household or '')}|{side}|{age}"
    return "g-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def import_sheet(data: bytes, filename: str = "guests.csv") -> ImportResult:
    res = ImportResult()
    rows = read_rows(data, filename)
    start = next((i for i, r in enumerate(rows) if any(c.strip() for c in r)), None)
    if start is None:
        res.issues.append(Issue(severity="error", code="EMPTY_SHEET", message="The sheet is empty."))
        return res
    cols, unknown = _header_map(rows[start])
    if "name" not in cols:
        res.issues.append(Issue(severity="error", code="NO_NAME_COLUMN", row=start + 1,
                                message="No 'name' column found in the header row."))
        return res
    if unknown:
        res.issues.append(Issue(severity="warning", code="UNKNOWN_COLUMNS", row=start + 1,
                                message=f"Ignored columns: {', '.join(unknown)}."))

    pending: list[tuple[int, dict]] = []
    for i in range(start + 1, len(rows)):
        rownum = i + 1
        r = rows[i]
        if not any(c.strip() for c in r):
            continue

        def cell(key: str) -> str:
            j = cols.get(key)
            return clean_text(r[j]) if j is not None and j < len(r) else ""

        errs: list[str] = []
        name = cell("name")
        if not name:
            errs.append("name is blank")
        side = SIDES.get(cell("side").casefold())
        if side is None:
            errs.append(f"side '{cell('side')}' is not bride/groom/both")
        age = None
        if cell("age"):
            m = _AGE.match(cell("age"))
            if not m or int(m.group(1)) > 120:
                errs.append(f"age '{cell('age')}' is not a number of years")
            else:
                age = int(m.group(1))
        rsvp = RSVPS.get(cell("rsvp").casefold())
        if rsvp is None:
            errs.append(f"RSVP '{cell('rsvp')}' is not yes/no/maybe")
        diet_raw = cell("diet").casefold()
        diet = DIETS.get(diet_raw, "?")
        if diet == "?":
            errs.append(f"diet '{cell('diet')}' is not veg/jain/non-veg")
        flags = []
        for col, flag in FLAG_COLUMNS.items():
            v = cell(col).casefold()
            if v in TRUE:
                flags.append(flag)
            elif v not in FALSE:
                errs.append(f"{col} '{cell(col)}' is not yes/no")
        if errs:
            res.issues.append(Issue(severity="error", code="BAD_ROW", row=rownum,
                                    message=f"Row {rownum}: " + "; ".join(errs) + "."))
            continue
        pending.append((rownum, {
            "id": cell("id") or None, "name": name, "side": side, "household": cell("household") or None, "age": age,
            "flags": flags, "diet": diet, "rsvp": rsvp, "phone": cell("phone") or None,
            "languages": [x for x in re.split(r"[,/;]", cell("languages")) if x.strip()],
            "tags": [x for x in re.split(r"[,/;]", cell("tags")) if x.strip()],
            "pinned_zone": cell("zone") or None, "notes": cell("notes"), "_plus": cell("plus_one_of"),
        }))

    # IDs: given ids must be unique; generated ids come from the row's content (not its position), so reordering the
    # sheet never changes them. Identical rows get -2, -3 and a duplicate warning.
    used: dict[str, int] = {}
    for rownum, d in pending:
        if d["id"]:
            if d["id"] in used:
                res.issues.append(Issue(severity="error", code="DUPLICATE_ID", row=rownum,
                                        message=f"Row {rownum}: id {d['id']} also used on row {used[d['id']]}."))
                continue
            gid = d["id"]
        else:
            base = _auto_id(d["name"], d["household"], d["side"], d["age"])
            gid, n = base, 1
            while gid in used:
                n += 1
                gid = f"{base}-{n}"
            if n > 1:
                res.issues.append(Issue(severity="warning", code="POSSIBLE_DUPLICATE", row=rownum, guests=[gid],
                                        message=f"Row {rownum}: {d['name']} looks identical to row {used[base]}; "
                                                f"kept both."))
        used[gid] = rownum
        plus = d.pop("_plus")
        d["id"] = gid
        g = Guest.model_validate(d)
        res.guests.append(g)
        d["_row"], d["_plus"] = rownum, plus

    index = NameIndex(res.guests)
    by_id = {g.id: g for g in res.guests}
    rows_of = {d["id"]: d for _, d in pending if "_row" in d}
    for gid, d in rows_of.items():
        rownum = d["_row"]
        if d["_plus"]:
            hits = index.lookup(d["_plus"])
            if len(hits) == 1 and hits[0] != gid:
                by_id[gid] = by_id[gid].model_copy(update={"plus_one_of": hits[0]})
                res.actions.append(MustTogether(a=hits[0], b=gid, source=Provenance(
                    channel="sheet", text=d["_plus"], rule_id="SHEET-PLUS-ONE", row=rownum)))
            else:
                res.questions.append(Question(
                    code="NAME_AMBIGUOUS" if hits else "NAME_NOT_FOUND", guest=gid, row=rownum, text=d["_plus"],
                    candidates=hits, message=f"Row {rownum}: plus-one of '{d['_plus']}' — "
                    + ("which one? " + "; ".join(index.describe(h) for h in hits) if hits else "no such guest.")))
        if d["notes"]:
            tr = parse_tags(d["notes"], gid, index, row=rownum)
            res.actions.extend(tr.actions)
            res.questions.extend(tr.questions)
            if tr.remainder:
                res.unparsed_notes[gid] = tr.remainder
    res.guests = [by_id[g.id] for g in res.guests]
    return res
