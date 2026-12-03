export type RiskState = 0 | 1 | 2 | 3; // normal, elevated, warning, flooding now

// SAFETY: no green. State 0 is a neutral slate ("no forecast warning"), because
// green reads as "safe to drive" and the model can't promise that.
// Labels live in lib/i18n.ts.
export const STATE_COLORS = ["#8a9bb0", "#e8b200", "#f76707", "#c92a2a"];
export const NO_DATA_COLOR = "#ffffff";      // Unknown: white with a dashed gray ring
export const NO_DATA_STROKE = "#5c6670";

export interface Gauge {
  id: string;
  name: string;
  lat: number;
  lon: number;
  threshold_ft: number | null;
  nws_flood_stage_ft: number | null;
  drainage_area_sqmi: number | null;
}

export interface Crossing {
  id: string;
  road: string;
  stream: string;
  county: string;
  type: string;
  location: string;
  lat: number;
  lon: number;
  gauge_id: string | null;
  match_type: string;
  match_quality: "good" | "fair" | "weak";
  gauge_dist_km: number | null;
  event_rain_in: number;
}

export interface LiveGauge {
  site_id: string;
  obs_time: string;
  stage_ft: number;
  pred_1h_ft: number;
  pred_2h_ft: number;
  pred_3h_ft: number;
  threshold_ft: number;
  state: RiskState;
  updated_at: string;
}

// One replay frame: g[siteId] = [state, level now, forecast +1 h, +2 h, +3 h]
export interface ReplayFrame {
  t: string;
  r: number;   // index into Replay.rain: radar for the most recent completed hour (-1 = none)
  g: Record<string, [RiskState, number | null, number | null, number | null, number | null]>;
}

export interface Replay {
  grid: { rows: number; cols: number; north: number; south: number; west: number; east: number };
  step_minutes: number;
  rain: number[][];
  frames: ReplayFrame[];
}
