// Shared types mirroring the backend layout / state model.

export interface Segment {
  id: string; name: string;
  ax: number; ay: number; bx: number; by: number;
  via: [number, number][];
  length_mm: number; block_id: string | null;
  gradient: number; kind: string; platform: string;
  element: "segment";
}

export interface Turnout {
  id: string; name: string;
  hx: number; hy: number; nx: number; ny: number; rx: number; ry: number;
  position: "normal" | "reverse";
  length_normal_mm: number; length_reverse_mm: number;
  block_id: string | null; failed: boolean; locked_by: string | null;
  accessory_address: number;
  element: "turnout";
}

export interface Signal {
  id: string; name: string; element_id: string; port: string;
  aspect: string; x: number; y: number;
}

export interface Route {
  id: string; name: string; entry_signal_id: string;
  blocks: string[]; points: Record<string, string>; active: boolean;
}

export interface Camera { id: string; name: string; url: string; location: { x?: number; y?: number }; }

export interface Layout {
  name: string;
  segments: Segment[];
  turnouts: Turnout[];
  signals: Signal[];
  routes: Route[];
  cameras: Camera[];
}

export interface Loco {
  id: string; name: string; dcc_address: number; loco_type: string;
  max_scale_mph: number; accel_rate: number; brake_rate: number;
  estop_rate: number; mass_t: number; speed_steps: number;
  num_functions: number; length_mm: number; momentum: number;
}

export interface TrainState {
  id: string; name: string; loco_ids: string[];
  direction: number; throttle_step: number;
  speed_mm_s: number; scale_mph: number; estop: boolean;
  functions: Record<string, boolean>;
  block: string | null; x: number | null; y: number | null;
  locked_by: string | null; loco_name: string | null;
}

export interface LiveState {
  sim_time: number; tick: number; global_estop: boolean; track_power: boolean;
  trains: TrainState[];
  occupancy: Record<string, string[]>;
  occupancy_all: Record<string, string[]>;
  turnouts: Record<string, { position: string; failed: boolean; locked_by: string | null }>;
  signals: Record<string, string>;
  routes: Record<string, { active: boolean; name: string; entry_signal_id: string }>;
}

export interface EventItem {
  id: string; ts: number; level: string; source: string;
  message: string; context: Record<string, unknown>;
}

export interface RouteInfo {
  id: string; name: string; entry_signal_id: string; active: boolean;
  blocks: string[]; points: Record<string, string>; conflicts: string[];
}
