import pytest

from shaadi.model import Guest, Heater, Instance, Landmark, Relation, Settings, Venue, Wind, Zone


def make_instance(guests, zones, relations=(), heaters=(), landmarks=(), settings=None, wind=None) -> Instance:
    """Small hand-built instances for exact tests."""
    gs = [g if isinstance(g, Guest) else Guest(**g) for g in guests]
    zs = [z if isinstance(z, Zone) else Zone(**z) for z in zones]
    rs = [r if isinstance(r, Relation) else Relation(**r) for r in relations]
    hs = [h if isinstance(h, Heater) else Heater(**h) for h in heaters]
    ls = [l if isinstance(l, Landmark) else Landmark(**l) for l in landmarks]
    return Instance(guests=gs, relations=rs, venue=Venue(zones=zs, heaters=hs, landmarks=ls, wind=wind or Wind()),
                    settings=settings or Settings())


@pytest.fixture
def small():
    """Two warm-ish zones: W (indoor, warm, accessible) and C (cold). Nani (84) must be warm."""
    return make_instance(
        guests=[
            {"id": "nani", "name": "Kamla Sharma", "age": 84, "household": "sharma"},
            {"id": "rohan", "name": "Rohan Sharma", "age": 26, "household": "sharma"},
            {"id": "dada", "name": "Mohan Verma", "age": 78, "flags": ["wheelchair"], "household": "verma"},
            {"id": "dadi", "name": "Lata Verma", "age": 74, "household": "verma"},
            {"id": "chachi", "name": "Sunita Sharma", "age": 50, "household": "sharma2"},
            {"id": "x", "name": "Amit Iyer", "age": 30},
        ],
        zones=[{"id": "W", "capacity": 4, "indoor": True, "accessible": True},
               {"id": "C", "capacity": 4, "x": 200}],
        relations=[{"a": "dada", "b": "dadi", "kind": "must_together"},
                   {"a": "nani", "b": "chachi", "kind": "keep_apart"},
                   {"a": "rohan", "b": "x", "kind": "prefer", "weight": 2}],
    )
