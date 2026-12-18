"""The demo wedding: the generated Sharma × Verma guest list in a measured lawn, laid out by the layout solver.

One definition for the website's replay files (scripts/make_demo.py) and the live sandbox (shaadi_aws.api).
"""
from __future__ import annotations

from .generator import GenConfig, generate
from .layout import apply_layout
from .model import Instance, Landmark, LayoutSpec, TableType, Venue

SEED, GUESTS = 2026, 150
NAME = "Demo wedding: Sharma × Verma"

# A 36 m x 28 m lawn: stage on the north side, DJ beside it, washrooms on both side walls, food along the south wall,
# the gate in the middle of the south wall. Decimetres throughout.
LANDMARKS = [
    Landmark(kind="stage", x=180, y=30, w=120, h=50, name="Stage"),
    Landmark(kind="dj", x=318, y=30, w=30, h=30, name="DJ"),
    Landmark(kind="washroom", x=8, y=150, w=16, h=40, name="Washrooms"),
    Landmark(kind="washroom", x=352, y=150, w=16, h=40, name="Washrooms"),
    Landmark(kind="counter_veg", x=70, y=270, w=70, h=14, name="Veg"),
    Landmark(kind="counter_jain", x=120, y=270, w=30, h=14, name="Jain"),
    Landmark(kind="counter_nonveg", x=290, y=270, w=70, h=14, name="Non-veg"),
    Landmark(kind="entrance", x=180, y=278, w=40, h=4, name="Gate"),
]
SPEC = LayoutSpec(table_types=[TableType(id="r5", name="5 ft round", w=15, seats=8),
                               TableType(id="r6", name="6 ft round", w=18, seats=10)],
                  heaters_available=6)


def demo_instance(log=None) -> Instance:
    """The demo wedding with its tables and heaters placed (deterministic)."""
    inst = generate(SEED, GenConfig(guests=GUESTS)).model_copy(update={"event_name": NAME})
    inst = inst.model_copy(update={"venue": Venue(width=360, depth=280, landmarks=LANDMARKS, wind=inst.venue.wind),
                                   "layout": SPEC})
    out, res = apply_layout(inst, log)
    if res.status != "ok":
        raise RuntimeError(f"the demo venue no longer lays out: {res.message}")
    return out
