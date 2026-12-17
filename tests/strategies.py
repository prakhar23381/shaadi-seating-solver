"""Hypothesis strategies for tiny random weddings (small enough to brute-force)."""
from hypothesis import strategies as st

from shaadi.model import Guest, Heater, Instance, Landmark, Relation, Settings, Venue, Wind, Zone

FLAGS = ["wheelchair", "infant", "pregnant", "health_sensitive", "vip", "walker"]


@st.composite
def tiny_instances(draw, max_guests=6, max_zones=3, max_weight=5):
    n = min(max_guests, draw(st.sampled_from([1, 2, 3, 4, 4, 5, 5, 6, 6, 6, 7, 8])))
    guests = []
    for i in range(n):
        flags = draw(st.lists(st.sampled_from(FLAGS), max_size=2, unique=True)) if draw(st.integers(0, 3)) == 0 else []
        guests.append(Guest(
            id=f"g{i}", name=f"G{i}", age=draw(st.sampled_from([4, 30, 50, 70, 86])), flags=flags,
            household=draw(st.sampled_from([None, None, "h1", "h2"])),
            diet=draw(st.sampled_from([None, "veg", "jain", "nonveg"])),
            rsvp=draw(st.sampled_from(["confirmed"] * 10 + ["declined", "maybe"]))))
    nz = draw(st.sampled_from([1, 2, 2, 3, 3, 3][: 2 * max_zones]))
    nz = min(nz, max_zones)
    zones = [Zone(id=f"Z{j}", capacity=draw(st.sampled_from([1, 2, 3, 4, 4, 5, 5])), x=j * 70, y=draw(st.sampled_from([0, 60, 120])),
                  indoor=draw(st.booleans()) and draw(st.booleans()), accessible=draw(st.booleans()))
             for j in range(nz)]
    heaters = [Heater(id=f"H{k}", x=draw(st.integers(0, 150)), y=draw(st.integers(0, 120)),
                      power=draw(st.integers(1, 2)), status=draw(st.sampled_from(["on", "on", "failed"])))
               for k in range(draw(st.integers(0, 2)))]
    landmarks = [Landmark(kind=k, x=draw(st.integers(-50, 250)), y=draw(st.integers(-50, 200)))
                 for k in ("stage", "dj", "washroom", "counter_veg", "counter_jain")]
    rels = []
    if n >= 2:
        for _ in range(draw(st.integers(0, 6))):
            a, b = draw(st.sampled_from(range(n))), draw(st.sampled_from(range(n)))
            if a == b:
                continue
            kind = draw(st.sampled_from(["must_together", "keep_apart", "prefer", "prefer", "prefer"]))
            w = draw(st.integers(-max_weight, max_weight).filter(lambda x: x != 0)) if kind == "prefer" else 0
            rels.append(Relation(a=f"g{a}", b=f"g{b}", kind=kind, weight=w))
    settings = Settings(critical_hard=draw(st.booleans()), min_fill_pct=draw(st.sampled_from([0, 50, 75])),
                        household_weight=draw(st.sampled_from([0, 1, 3])), dj_noise_radius=60, washroom_far=150,
                        counter_far=120)
    return Instance(guests=guests, relations=rels,
                    venue=Venue(zones=zones, heaters=heaters, landmarks=landmarks,
                                wind=Wind(direction=draw(st.sampled_from("NESW")), strength=draw(st.integers(0, 2)))),
                    settings=settings)
