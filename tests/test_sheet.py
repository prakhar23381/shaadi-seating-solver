import io

from openpyxl import Workbook

from shaadi.actions import KeepApart, MustTogether, Pin, Prefer, UpdateGuest, apply_actions
from shaadi.model import Instance
from shaadi.sheet import import_sheet

CSV = """﻿Naam,Paksh,Parivar,Umar,Wheelchair,RSVP,Khana,Plus one of,Notes,Favourite colour
Kamla Sharma ji,ladki,Sharma,84 saal,no,haan,veg,,#health @with:Rohan Sharma @apart:"Sunita (groom)",red

Rohan Sharma,bride,Sharma,26,,yes,non-veg,,,blue
Sunita Mehta,groom,Mehta,50,,yes,jain,,,
Sunita Sharma,bride,Sharma,48,,maybe,,,,
Priya Iyer,bride,,29,n,y,veg,Rohan Sharma,@near:Sunita,
Ghost Row,bride,,eighty,maybe,y,meat,,,
"""


def by_name(res, name):
    return next(g for g in res.guests if g.name == name)


def test_csv_with_bom_hinglish_headers_and_blank_rows():
    res = import_sheet(CSV.encode("utf-8"), "guests.csv")
    assert [g.name for g in res.guests] == ["Kamla Sharma ji", "Rohan Sharma", "Sunita Mehta", "Sunita Sharma",
                                            "Priya Iyer"]
    nani = by_name(res, "Kamla Sharma ji")
    assert (nani.side, nani.household, nani.age, nani.rsvp, nani.diet) == ("bride", "Sharma", 84, "confirmed", "veg")
    assert by_name(res, "Sunita Sharma").rsvp == "maybe"
    assert by_name(res, "Rohan Sharma").diet == "nonveg"
    assert any(i.code == "UNKNOWN_COLUMNS" and "Favourite colour" in i.message for i in res.issues)


def test_bad_row_is_reported_with_its_number_and_every_problem():
    res = import_sheet(CSV.encode("utf-8"))
    bad = [i for i in res.errors if i.code == "BAD_ROW"]
    assert len(bad) == 1 and bad[0].row == 8
    for part in ("age 'eighty'", "wheelchair 'maybe'", "diet 'meat'"):
        assert part in bad[0].message


def test_tags_and_plus_one_become_proposed_actions():
    res = import_sheet(CSV.encode("utf-8"))
    ids = {g.name: g.id for g in res.guests}
    nani, rohan, priya = ids["Kamla Sharma ji"], ids["Rohan Sharma"], ids["Priya Iyer"]
    kinds = [(type(a).__name__, getattr(a, "a", getattr(a, "guest", None)), getattr(a, "b", None)) for a in res.actions]
    assert ("UpdateGuest", nani, None) in kinds
    assert ("MustTogether", nani, rohan) in kinds
    assert ("KeepApart", nani, ids["Sunita Mehta"]) in kinds          # "(groom)" picked the groom-side Sunita
    assert ("MustTogether", rohan, priya) in kinds                     # plus-one
    assert by_name(res, "Priya Iyer").plus_one_of == rohan
    # "@near:Sunita" is ambiguous: a question, not a guess
    q = [q for q in res.questions if q.guest == priya]
    assert len(q) == 1 and q[0].code == "NAME_AMBIGUOUS" and len(q[0].candidates) == 2
    tag = next(a for a in res.actions if isinstance(a, KeepApart))
    assert tag.source.channel == "tag" and tag.source.row == 2
    assert tag.source.text[slice(*tag.source.span)].startswith("@apart:")


def test_generated_ids_do_not_depend_on_row_order():
    lines = CSV.splitlines()
    reordered = "\n".join([lines[0]] + list(reversed(lines[1:]))) + "\n"
    a = {g.name: g.id for g in import_sheet(CSV.encode("utf-8")).guests}
    b = {g.name: g.id for g in import_sheet(reordered.encode("utf-8")).guests}
    assert a == b


def test_identical_rows_are_kept_with_a_warning():
    data = "name,household\nAsha Rao,Rao\nAsha Rao,Rao\n".encode()
    res = import_sheet(data)
    assert len({g.id for g in res.guests}) == 2
    assert [i.code for i in res.issues] == ["POSSIBLE_DUPLICATE"]


def test_given_ids_must_be_unique_and_missing_name_column():
    res = import_sheet(b"id,name\nA1,One\nA1,Two\n")
    assert [i.code for i in res.errors] == ["DUPLICATE_ID"]
    assert import_sheet(b"who,age\nX,3\n").errors[0].code == "NO_NAME_COLUMN"
    assert import_sheet(b"\n\n").errors[0].code == "EMPTY_SHEET"


def test_xlsx_with_merged_household_cells():
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Family", "Age"])
    ws.append(["Ramesh Gupta", "Gupta", 61])
    ws.append(["Savita Gupta", None, 58.0])
    ws.merge_cells("B2:B3")
    buf = io.BytesIO()
    wb.save(buf)
    res = import_sheet(buf.getvalue(), "guests.xlsx")
    assert not res.errors
    assert [(g.household, g.age) for g in res.guests] == [("Gupta", 61), ("Gupta", 58)]


def test_confirmed_actions_apply_to_an_instance():
    res = import_sheet(CSV.encode("utf-8"))
    inst, issues = apply_actions(Instance(guests=res.guests), res.actions)
    assert not issues
    nani = next(g for g in inst.guests if g.name.startswith("Kamla"))
    assert nani.flags == ["health_sensitive"]
    assert {r.kind for r in inst.relations} == {"must_together", "keep_apart"}
    assert all(r.source is not None for r in inst.relations)


def test_unknown_tags_and_unknown_names_become_questions():
    res = import_sheet(b"name,notes\nA One,#flying @with:Nobody @apart:A_One\n")
    codes = sorted(q.code for q in res.questions)
    assert codes == ["NAME_NOT_FOUND", "NAME_NOT_FOUND", "UNKNOWN_TAG"]
    assert res.unparsed_notes == {}


def test_free_text_is_kept_for_the_language_parser():
    res = import_sheet("name,notes\nNani,ghutne kharab hain #age:84 heater ke paas\n".encode())
    gid = res.guests[0].id
    assert res.unparsed_notes[gid] == "ghutne kharab hain heater ke paas"
    assert any(isinstance(a, UpdateGuest) and a.age == 84 for a in res.actions)
