export type RiskState = 0 | 1 | 2 | 3; // normal, elevated, warning, flooding now

export const STATE_LABELS = ["Normal", "Elevated", "Warning: flood predicted", "Flooding now"];
export const STATE_COLORS = ["#2f9e44", "#e0b400", "#f76707", "#c92a2a"];
export const NO_DATA_COLOR = "#9aa0a6";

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

// One replay frame: g[siteId] = [state, stage, predicted max next 3 h]
export interface ReplayFrame {
  t: string;
  g: Record<string, [RiskState, number | null, number | null]>;
  rain: number[];
}

export interface Replay {
  grid: { rows: number; cols: number; north: number; south: number; west: number; east: number };
  frames: ReplayFrame[];
}
