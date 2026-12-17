from shaadi.model import Heater, Venue, Wind, Zone
from shaadi.warmth import failed_heater_impact, heater_heat, zone_warmth, wind_exposure


def venue(zones, heaters=(), wind=Wind()):
    return Venue(zones=zones, heaters=list(heaters), wind=wind)


def test_indoor_is_always_fully_warm():
    v = venue([Zone(id="Z", capacity=8, indoor=True)], wind=Wind(direction="N", strength=3))
    assert zone_warmth(v) == {"Z": 3}


def test_heater_falloff_by_distance():
    h = Heater(id="H", x=0, y=0, power=1)
    assert heater_heat(Zone(id="a", capacity=1, x=20, y=0), h) == 3
    assert heater_heat(Zone(id="b", capacity=1, x=40, y=0), h) == 2
    assert heater_heat(Zone(id="c", capacity=1, x=60, y=0), h) == 1
    assert heater_heat(Zone(id="d", capacity=1, x=61, y=0), h) == 0
    assert heater_heat(Zone(id="a", capacity=1, x=20, y=0), h.model_copy(update={"status": "failed"})) == 0


def test_warmth_is_clamped_to_three():
    hs = [Heater(id=f"H{i}", x=0, y=0, power=3) for i in range(3)]
    assert zone_warmth(venue([Zone(id="Z", capacity=8)], hs)) == {"Z": 3}


def test_wind_exposes_the_upwind_third_only():
    zones = [Zone(id=f"Z{i}", capacity=8, x=0, y=y) for i, y in enumerate((0, 50, 100))]
    exp = wind_exposure(venue(zones, wind=Wind(direction="N", strength=2)))
    assert exp == {"Z0": 2, "Z1": 1, "Z2": 0}          # wind from the north hits small y first
    exp = wind_exposure(venue(zones, wind=Wind(direction="S", strength=2)))
    assert exp == {"Z0": 0, "Z1": 1, "Z2": 2}


def test_sheltered_zone_ignores_wind():
    zones = [Zone(id="A", capacity=8, y=0, sheltered=True), Zone(id="B", capacity=8, y=100)]
    assert wind_exposure(venue(zones, wind=Wind(direction="N", strength=3)))["A"] == 0


def test_failed_heater_impact_lists_colder_zones():
    zones = [Zone(id="near", capacity=8, x=10), Zone(id="far", capacity=8, x=500)]
    v = venue(zones, [Heater(id="H1", x=0, y=0, status="failed")])
    assert failed_heater_impact(v) == {"H1": [("near", 3, 0)]}
