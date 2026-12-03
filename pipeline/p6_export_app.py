"""Phase 6 (data side): export the files the web app reads.

Run (after p5):  .venv/bin/python pipeline/p6_export_app.py
Writes into app/public/data/:
  gauges.json     stream gauges + thresholds
  crossings.json  low-water crossings + their matched gauge
  replay.json     hour-by-hour Aug 2022 states + a coarse rain grid
  metrics.json    headline backtest numbers shown in the app
"""
import json

import numpy as np
import pandas as pd

from config import APP_DATA, OUTPUTS, PROCESSED

REPLAY_START = pd.Timestamp("2022-08-21T17:00Z")   # noon CDT Aug 21
REPLAY_END = pd.Timestamp("2022-08-23T05:00Z")     # midnight CDT Aug 22/23


def clean(x):
    """Replace NaN (blank cells in pandas) with None, which becomes JSON null.
    Python would otherwise write NaN, which browsers refuse to parse."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v) for v in x]
    if isinstance(x, float) and np.isnan(x):
        return None
    return x


def write_json(name, obj, **kw):
    # allow_nan=False makes json.dumps fail loudly if a NaN ever slips through
    (APP_DATA / name).write_text(json.dumps(clean(obj), allow_nan=False, **kw))


def main():
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.has_event_data]
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"]
    gj = [{"id": g.site_id, "name": g.name, "lat": g.lat, "lon": g.lon,
           "threshold_ft": None if pd.isna(thr.get(g.site_id)) else round(float(thr[g.site_id]), 2),
           "nws_flood_stage_ft": None if pd.isna(g.nws_flood_stage_ft) else g.nws_flood_stage_ft,
           "drainage_area_sqmi": None if pd.isna(g.drainage_area_sqmi) else g.drainage_area_sqmi}
          for g in gauges.itertuples()]
    write_json("gauges.json", gj)

    cx = pd.read_csv(PROCESSED / "crossings.csv")
    cj = [{"id": c.crossing_id, "road": c.road, "stream": c.stream, "county": c.county,
           "type": c.type, "location": c.location, "lat": c.lat, "lon": c.lon,
           "gauge_id": None if pd.isna(c.gauge_id) else c.gauge_id,
           "match_type": c.match_type, "match_quality": c.match_quality,
           "gauge_dist_km": None if pd.isna(c.gauge_dist_km) else round(float(c.gauge_dist_km), 1),
           "event_rain_in": c.event_rain_in}
          for c in cx.itertuples()]
    write_json("crossings.json", cj)

    # Replay: per hour, per gauge -> [state, stage, +1 h, +2 h, +3 h]
    st = pd.read_parquet(PROCESSED / "event_states.parquet")
    st = st[(st.time >= REPLAY_START) & (st.time <= REPLAY_END)]
    times = sorted(st.time.unique())
    frames = []
    mrms = np.load(PROCESSED / "mrms_event.npz")
    rain_t = pd.DatetimeIndex(pd.to_datetime(mrms["hour_end_utc"], utc=True))
    grid = mrms["rain_mm"][:, ::2, ::2]   # every 2nd cell: ~2 km, keeps the file small
    for t in times:
        s = st[st.time == t]
        i = rain_t.get_indexer([pd.Timestamp(t)])[0]
        rain = np.nan_to_num(grid[i]) if i >= 0 else np.zeros(grid.shape[1:])
        frames.append({
            "t": pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M:%SZ"),
            # g[site] = [state, level now, forecast +1 h, +2 h, +3 h]
            "g": {r.site_id: [int(r.state)] + [None if pd.isna(v) else round(float(v), 2)
                                               for v in (r.stage, r.pred_1h, r.pred_2h, r.pred_3h)]
                  for r in s.itertuples()},
            # rain in whole mm, row-major, north row first
            "rain": np.clip(np.round(rain), 0, 255).astype(int).flatten().tolist(),
        })
    lat, lon = mrms["lat"][::2], mrms["lon"][::2]
    replay = {"grid": {"rows": int(grid.shape[1]), "cols": int(grid.shape[2]),
                       "north": float(lat.max()), "south": float(lat.min()),
                       "west": float(lon.min()), "east": float(lon.max())},
              "frames": frames}
    write_json("replay.json", replay, separators=(",", ":"))

    summary = json.loads((OUTPUTS / "p5_backtest_summary.json").read_text())
    write_json("metrics.json", summary)
    print(f"Wrote {len(gj)} gauges, {len(cj)} crossings, {len(frames)} replay frames to {APP_DATA}")


if __name__ == "__main__":
    main()
