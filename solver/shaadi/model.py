"""Domain model: guests, venue (zones, heaters, landmarks, wind), relations, settings, plans.

Every number is an integer (positions in decimetres), so every computation is exact and identical on every machine.
"""
from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Flag = Literal["wheelchair", "walker", "health_sensitive", "infant", "pregnant", "vip"]
FLAGS: tuple[str, ...] = ("wheelchair", "walker", "health_sensitive", "infant", "pregnant", "vip")
Side = Literal["bride", "groom", "both"]
Rsvp = Literal["confirmed", "maybe", "pending", "declined"]
Diet = Literal["veg", "jain", "nonveg"]
ZoneKind = Literal["round_table", "sofa_cluster", "mandap_row", "long_table"]
LandmarkKind = Literal["stage", "dj", "washroom", "counter_veg", "counter_jain", "counter_nonveg", "entrance",
                       "dance_floor", "bar"]
AreaKind = Literal["indoor", "blocked"]
TableShape = Literal["round", "rect"]
RelationKind = Literal["must_together", "keep_apart", "prefer"]
WindDir = Literal["N", "E", "S", "W"]


def clean_text(s: str) -> str:
    """NFC-normalise and collapse whitespace, so the same name typed twice is the same string."""
    return " ".join(unicodedata.normalize("NFC", s).split())


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(_Strict):
    """Where a rule came from: kept with the rule so explanations can cite it."""

    channel: Literal["sheet", "tag", "note", "rule_builder", "rsvp_text", "ai_suggest", "generator", "api"]
    text: str = ""
    span: tuple[int, int] | None = None
    rule_id: str | None = None
    parser_version: str | None = None
    row: int | None = None
    confirmed_by: str | None = None


class Guest(_Strict):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    side: Side = "both"
    household: str | None = None
    age: int | None = Field(None, ge=0, le=120)
    flags: list[Flag] = Field(default_factory=list)
    diet: Diet | None = None
    languages: list[str] = Field(default_factory=list)
    rsvp: Rsvp = "confirmed"
    plus_one_of: str | None = None
    pinned_zone: str | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    phone: str | None = None

    @field_validator("id", "name")
    @classmethod
    def _text(cls, v: str) -> str:
        v = clean_text(v)
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("household", "plus_one_of", "pinned_zone")
    @classmethod
    def _opt_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = clean_text(v)
        return v or None

    @field_validator("flags")
    @classmethod
    def _flags(cls, v: list[str]) -> list[str]:
        return sorted(set(v))

    @field_validator("languages", "tags")
    @classmethod
    def _labels(cls, v: list[str]) -> list[str]:
        return sorted({clean_text(x).casefold() for x in v if clean_text(x)})

    def has(self, flag: str) -> bool:
        return flag in self.flags

    @property
    def seated(self) -> bool:
        """Everyone except declined guests gets a seat in the plan."""
        return self.rsvp != "declined"


class Zone(_Strict):
    """Any seating zone: a round table, a sofa cluster near a heater, a mandap row."""

    id: str = Field(min_length=1)
    name: str = ""
    kind: ZoneKind = "round_table"
    capacity: int = Field(ge=1, le=200, description="Chairs (adult places).")
    x: int = 0
    y: int = 0
    indoor: bool = False
    sheltered: bool = False
    accessible: bool = False
    status: Literal["active", "unavailable"] = "active"
    # Physical size of the table top in decimetres, for drawing to scale and for layout checks (0 = not given).
    # Round tables use w as the diameter. rot 90 turns a rectangle a quarter turn.
    w: int = Field(0, ge=0, le=200)
    h: int = Field(0, ge=0, le=200)
    rot: Literal[0, 90] = 0


class Heater(_Strict):
    id: str = Field(min_length=1)
    x: int
    y: int
    power: int = Field(1, ge=1, le=3)
    status: Literal["on", "failed"] = "on"


class Landmark(_Strict):
    """A point (w = h = 0) or a rectangle centred on (x, y). Distances are measured to the nearest edge."""

    kind: LandmarkKind
    x: int
    y: int
    w: int = Field(0, ge=0, le=2000)
    h: int = Field(0, ge=0, le=2000)
    name: str = ""


class Area(_Strict):
    """A rectangle centred on (x, y): a covered hall (tables inside are indoors) or a spot where nothing may stand
    (a pillar, a pool, a flower bed)."""

    kind: AreaKind
    x: int
    y: int
    w: int = Field(ge=1, le=2000)
    h: int = Field(ge=1, le=2000)
    name: str = ""


class Backdrop(_Strict):
    """An uploaded floor plan drawn under the venue. Only for display: it never changes a decision."""

    url: str
    x: int = 0                 # where the image's top-left corner sits, in decimetres
    y: int = 0
    w: int = Field(ge=1)       # the image's size on the floor, in decimetres (sets the scale)
    h: int = Field(ge=1)
    opacity: int = Field(45, ge=5, le=100)


class Wind(_Strict):
    direction: WindDir = "N"
    strength: int = Field(0, ge=0, le=3)


class Venue(_Strict):
    """Coordinates in decimetres: x grows east, y grows south. Wind 'N' blows from the north."""

    zones: list[Zone] = Field(default_factory=list)
    heaters: list[Heater] = Field(default_factory=list)
    landmarks: list[Landmark] = Field(default_factory=list)
    wind: Wind = Field(default_factory=Wind)
    width: int = Field(0, ge=0, le=5000, description="Room size west to east in decimetres (0 = not given).")
    depth: int = Field(0, ge=0, le=5000, description="Room size north to south in decimetres (0 = not given).")
    areas: list[Area] = Field(default_factory=list)
    backdrop: Backdrop | None = None


class Relation(_Strict):
    a: str
    b: str
    kind: RelationKind
    weight: int = Field(0, ge=-5, le=5, description="Only for 'prefer': -5 (keep apart if possible) .. +5.")
    source: Provenance | None = None

    @model_validator(mode="after")
    def _weight(self) -> "Relation":
        if self.kind == "prefer" and self.weight == 0:
            raise ValueError("a 'prefer' relation needs a non-zero weight")
        if self.kind != "prefer" and self.weight != 0:
            raise ValueError(f"'{self.kind}' is a hard rule and takes no weight")
        return self


class Settings(_Strict):
    # Seats, in half-seats so everything stays integer.
    half_seats_adult: int = 2
    half_seats_wheelchair: int = 3
    half_seats_infant: int = 0
    # Warmth
    warm_threshold: int = Field(2, ge=1, le=3, description="A zone with warmth >= this is 'warm'.")
    critical_hard: bool = Field(True, description="Tier-1 guests must sit in a warm zone (hard rule).")
    tier1_age: int = 80
    tier2_age: int = 65
    # Social
    household_weight: int = Field(3, ge=0, le=5, description="Soft reward per household pair seated together.")
    # Comfort (all distances in decimetres)
    dj_noise_radius: int = Field(80, description="Elders this close to the DJ, dance floor or bar pay a penalty.")
    washroom_far: int = Field(100, description="Free distance from an elder to a washroom; each started "
                                               "stage_unit beyond it costs a point.")
    stage_unit: int = 50
    counter_far: int = Field(100, description="Free distance from a veg/Jain guest to their counter; each started "
                                              "stage_unit beyond it costs a point.")
    # Tidiness
    min_fill_pct: int = Field(50, ge=0, le=100)
    # Determinism
    seed: int = 1


class TableType(_Strict):
    """A kind of table the planner can rent or already has."""

    id: str = Field(min_length=1)
    name: str = ""
    shape: TableShape = "round"
    w: int = Field(ge=4, le=200, description="Diameter (round) or length (rect), decimetres.")
    h: int = Field(0, ge=0, le=200, description="Width of a rectangular table, decimetres.")
    seats: int = Field(ge=1, le=30)
    available: int | None = Field(None, ge=0, description="How many there are (None = as many as needed).")
    kind: ZoneKind = "round_table"

    @model_validator(mode="after")
    def _shape(self) -> "TableType":
        if self.shape == "rect" and self.h <= 0:
            raise ValueError("a rectangular table needs a width (h)")
        return self


class LayoutSpec(_Strict):
    """What the layout solver may use and the spacing rules it must keep. Distances in decimetres."""

    table_types: list[TableType] = Field(min_length=1)
    heaters_available: int | None = Field(None, ge=0, le=60,
                                          description="Place up to this many heaters (None = keep the venue's).")
    heater_power: int = Field(1, ge=1, le=3)
    chair_depth: int = Field(6, ge=0, le=20, description="Room for a pulled-out chair behind the table edge.")
    aisle: int = Field(10, ge=4, le=40, description="Clear walking space between the backs of two chairs.")
    wall_gap: int = Field(6, ge=0, le=40)
    stage_gap: int = Field(30, ge=0, le=150, description="Clear floor in front of the stage.")
    landmark_gap: int = Field(12, ge=0, le=60, description="Clear space around counters, washrooms, the DJ.")
    walkway: int = Field(24, ge=0, le=80, description="Width of the clear path from each entrance to the stage.")
    sightline_margin: int = Field(4, ge=0, le=15,
                                  description="How far seated guests reach beyond the table edge, for sightlines.")
    symmetric: bool = True
    seat_slack_pct: int = Field(10, ge=0, le=100, description="Extra seats beyond what the guests need.")
    warm_slack_pct: int = Field(25, ge=0, le=200, description="Extra warm seats for the most vulnerable.")
    accessible_within: int = Field(150, ge=0, le=1000, description="Tables this close to an entrance are step-free.")
    stage_facing: WindDir | None = Field(None, description="Which way the stage faces (None = away from its wall).")


class Instance(_Strict):
    """Everything the solver needs. The plan is a pure function of this (see canonical.instance_hash)."""

    schema_version: int = 1
    event_name: str = "Wedding"
    guests: list[Guest] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    venue: Venue = Field(default_factory=Venue)
    settings: Settings = Field(default_factory=Settings)
    layout: LayoutSpec | None = None


class Plan(BaseModel):
    """Extra keys (objective, manifest, ...) are allowed so a saved solve result can be read back as a plan."""

    assignment: dict[str, str] = Field(default_factory=dict, description="guest id -> zone id, seated guests only.")
