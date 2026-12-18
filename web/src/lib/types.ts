// Shapes of the solver's data, mirroring solver/shaadi/model.py and events.py.

export type Side = "bride" | "groom" | "both";
export type Flag = "wheelchair" | "walker" | "health_sensitive" | "infant" | "pregnant" | "vip";

export interface Guest {
  id: string;
  name: string;
  side: Side;
  household?: string | null;
  age?: number | null;
  flags: Flag[];
  diet?: "veg" | "jain" | "nonveg" | null;
  languages: string[];
  rsvp: "confirmed" | "maybe" | "pending" | "declined";
  plus_one_of?: string | null;
  pinned_zone?: string | null;
  tags: string[];
  notes: string;
}

export type ZoneKind = "round_table" | "sofa_cluster" | "mandap_row" | "long_table";

export interface Zone {
  id: string;
  name: string;
  kind: ZoneKind;
  capacity: number;
  x: number;
  y: number;
  indoor: boolean;
  sheltered: boolean;
  accessible: boolean;
  status: "active" | "unavailable";
  /** table-top size in decimetres (round: w is the diameter); 0 = not given */
  w?: number;
  h?: number;
  rot?: 0 | 90;
}

export interface Heater {
  id: string;
  x: number;
  y: number;
  power: number;
  status: "on" | "failed";
}

export type LandmarkKind =
  | "stage" | "dj" | "washroom" | "counter_veg" | "counter_jain" | "counter_nonveg" | "entrance"
  | "dance_floor" | "bar";

export type Dir = "N" | "E" | "S" | "W";

/** A point (w = h = 0) or a rectangle centred on (x, y), in decimetres. */
export interface Landmark {
  kind: LandmarkKind;
  x: number;
  y: number;
  w?: number;
  h?: number;
  name?: string;
}

export interface Area {
  kind: "indoor" | "blocked";
  x: number;
  y: number;
  w: number;
  h: number;
  name?: string;
}

export interface Backdrop {
  url: string;
  x: number;
  y: number;
  w: number;
  h: number;
  opacity: number;
}

export interface Venue {
  zones: Zone[];
  heaters: Heater[];
  landmarks: Landmark[];
  wind: { direction: Dir; strength: number };
  /** room size in decimetres; 0 or missing = not measured */
  width?: number;
  depth?: number;
  areas?: Area[];
  backdrop?: Backdrop | null;
}

export interface TableType {
  id: string;
  name: string;
  shape: "round" | "rect";
  w: number;
  h: number;
  seats: number;
  available: number | null;
  kind: ZoneKind;
}

export interface LayoutSpec {
  table_types: TableType[];
  heaters_available: number | null;
  heater_power: number;
  chair_depth: number;
  aisle: number;
  wall_gap: number;
  stage_gap: number;
  landmark_gap: number;
  walkway: number;
  sightline_margin: number;
  symmetric: boolean;
  seat_slack_pct: number;
  warm_slack_pct: number;
  accessible_within: number;
  stage_facing: Dir | null;
}

export interface Settings {
  warm_threshold: number;
  tier1_age: number;
  tier2_age: number;
  [k: string]: unknown;
}

export interface Instance {
  event_name: string;
  guests: Guest[];
  relations: { a: string; b: string; kind: string; weight: number }[];
  venue: Venue;
  settings: Settings;
  layout?: LayoutSpec | null;
}

export type Phase = "LAYOUT" | "PRE" | "WARMTH" | "STAGE" | "MOVE" | "LNS" | "RUN" | "VERIFY" | "DIAG" | "AWS" | string;

export interface SolverEvent {
  run_id: string;
  seq: number;
  ts: number;
  phase: Phase;
  kind: string;
  guests?: string[];
  zones?: string[];
  delta?: Record<string, number>;
  message: string;
  source?: string;
  moves?: Record<string, string>;
}

export interface PlanDoc {
  assignment: Record<string, string>;
  objective?: Record<string, number>;
  status?: string;
  winner?: string;
}
