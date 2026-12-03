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
    # Replay of the HEADLINE model (15-minute steps, p15_headline.py), one frame per
    # 15 minutes. Radar rain is hourly, so each hourly grid is stored once and a
    # frame points to the most recent COMPLETED hour (r = index, -1 = none).
    st = pd.read_parquet(PROCESSED / "event_states15.parquet")
    st = st[(st.time >= REPLAY_START) & (st.time <= REPLAY_END)]
    times = sorted(st.time.unique())
    mrms = np.load(PROCESSED / "mrms_event.npz")
    rain_t = pd.DatetimeIndex(pd.to_datetime(mrms["hour_end_utc"], utc=True))
    grid = mrms["rain_mm"][:, ::2, ::2]   # every 2nd cell: ~2 km, keeps the file small
    used = sorted({int(i) for t in times for i in [rain_t.get_indexer([pd.Timestamp(t).floor("1h")])[0]] if i >= 0})
    pos = {i: j for j, i in enumerate(used)}
    rain_list = [np.clip(np.round(np.nan_to_num(grid[i])), 0, 255).astype(int).flatten().tolist() for i in used]
    frames = []
    for t in times:
        s = st[st.time == t]
        i = rain_t.get_indexer([pd.Timestamp(t).floor("1h")])[0]
        frames.append({
            "t": pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "r": pos.get(int(i), -1),
            # g[site] = [state, level now, forecast +1 h, +2 h, +3 h]
            "g": {r.site_id: [int(r.state)] + [None if pd.isna(v) else round(float(v), 2)
                                               for v in (r.stage, r.p1, r.p2, r.p3)]
                  for r in s.itertuples()},
        })
    lat, lon = mrms["lat"][::2], mrms["lon"][::2]
    replay = {"grid": {"rows": int(grid.shape[1]), "cols": int(grid.shape[2]),
                       "north": float(lat.max()), "south": float(lat.min()),
                       "west": float(lon.min()), "east": float(lon.max())},
              "step_minutes": 15, "rain": rain_list, "frames": frames}
    write_json("replay.json", replay, separators=(",", ":"))

    write_json("metrics.json", {"headline": json.loads((OUTPUTS / "p15_headline.json").read_text()),
                                "round1_hourly": json.loads((OUTPUTS / "p5_backtest_summary.json").read_text())})
    print(f"Wrote {len(gj)} gauges, {len(cj)} crossings, {len(frames)} replay frames to {APP_DATA}")


if __name__ == "__main__":
    main()
