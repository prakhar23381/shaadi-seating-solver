import pytest
from pydantic import ValidationError

from shaadi.actions import (ActionList, GroupTogether, Pin, Prefer, Selector, SetHeater, SetRsvp, SetZone,
                            UpdateGuest, apply_actions)


def test_action_list_round_trips_through_json(small):
    al = ActionList(actions=[Prefer(a="rohan", b="x", weight=4), Pin(guest="x", zone="C"),
                             SetHeater(heater="H1", status="failed")])
    assert ActionList.model_validate_json(al.model_dump_json()) == al


def test_unknown_action_type_is_rejected():
    with pytest.raises(ValidationError):
        ActionList.model_validate({"actions": [{"type": "drop_table", "zone": "Z1"}]})


def test_apply_skips_unknown_ids_with_issues(small):
    inst, issues = apply_actions(small, [Prefer(a="rohan", b="nobody", weight=2), SetZone(zone="Z9", status="active"),
                                         SetHeater(heater="H9", status="on")])
    assert [i.code for i in issues] == ["ACTION_UNKNOWN_GUEST", "ACTION_UNKNOWN_ZONE", "ACTION_UNKNOWN_HEATER"]
    assert inst == small


def test_group_together_expands_to_pairs(small):
    inst, issues = apply_actions(small, [GroupTogether(selector=Selector(household="sharma"), weight=4)])
    assert not issues
    new = [r for r in inst.relations if r not in small.relations]
    assert [(r.a, r.b, r.weight) for r in new] == [("nani", "rohan", 4)]


def test_update_rsvp_zone_and_flags(small):
    inst, _ = apply_actions(small, [UpdateGuest(guest="x", add_flags=["vip", "walker"], age=66),
                                    UpdateGuest(guest="x", remove_flags=["walker"]),
                                    SetRsvp(guests=["chachi"], rsvp="declined"),
                                    SetZone(zone="C", status="unavailable")])
    g = {g.id: g for g in inst.guests}
    assert g["x"].flags == ["vip"] and g["x"].age == 66 and g["chachi"].rsvp == "declined"
    assert {z.id: z.status for z in inst.venue.zones}["C"] == "unavailable"
