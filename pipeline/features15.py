"""Features on a 15-MINUTE clock (Round 2, item 6a).

Same ideas as features.py (and the same leakage rule: only the past), but every
row is a gauge at a 15-minute time step, so a forecast can be issued every 15
minutes instead of every hour. Two extra features exist only at this time step:
rise_15m and rise_30m (how fast the creek rose in the last 15 / 30 minutes).

Rain: airport rain is reported once an hour (at ~:53), so at a 15-minute time t
the rain features describe the hours that had ENDED by t (no peeking into the
current hour).
"""
import numpy as np
import pandas as pd

from features import RAIN_WINDOWS, gauge_rain, nearest_rain_gauges

FEATURES15 = [
    "stage_above_7d_min", "rise_15m", "rise_30m", "rise_1h", "rise_3h", "rise_6h",
    *[f"rain_{w}h" for w in RAIN_WINDOWS], "rain_max_1h_nearby",
    "up_rise_1h", "up_rise_3h", "has_upstream", "log_drainage_area",
    "hour_sin", "hour_cos", "month_sin", "month_cos",
]
STEPS_PER_H = 4


def to_15min(s):
    """Last reading in each 15-minute bin, labeled by the bin END (like hourly)."""
    return s.resample("15min", label="right", closed="right").last()


def build_features15(stage15, rain_hourly, gauges, rain_gauges, upstream, horizons=(1, 2, 3), with_targets=True):
    """stage15: wide table on a 15-min clock (columns = gauges)."""
    stage = stage15.sort_index().ffill(limit=3 * STEPS_PER_H).astype("float32")
    idx = stage.index
    near = nearest_rain_gauges(gauges, rain_gauges)
    d1, d3 = stage.diff(STEPS_PER_H), stage.diff(3 * STEPS_PER_H)
    local = idx.tz_convert("America/Chicago")
    hour = local.hour + local.minute / 60
    rows = []
    for g in gauges.itertuples():
        sid = g.site_id
        if sid not in stage.columns:
            continue
        s = stage[sid]
        df = pd.DataFrame(index=idx)
        df["site_id"] = sid
        df["stage"] = s
        df["stage_above_7d_min"] = s - s.rolling(7 * 24 * STEPS_PER_H, min_periods=24 * STEPS_PER_H).min()
        df["rise_15m"] = s.diff(1)
        df["rise_30m"] = s.diff(2)
        df["rise_1h"] = s.diff(STEPS_PER_H)
        df["rise_3h"] = s.diff(3 * STEPS_PER_H)
        df["rise_6h"] = s.diff(6 * STEPS_PER_H)
        r, rmax = gauge_rain(rain_hourly, *near[sid])
        rf = pd.DataFrame({f"rain_{w}h": r.rolling(w, min_periods=1).sum() for w in RAIN_WINDOWS})
        rf["rain_max_1h_nearby"] = rmax
        # hourly values labeled at the hour's END -> valid from that moment until the next hour ends
        rf = rf.reindex(rf.index.union(idx)).ffill(limit=STEPS_PER_H).reindex(idx)
        for c in rf.columns:
            df[c] = rf[c].astype("float32")
        ups = [u for u in upstream.get(sid, []) if u in stage.columns]
        df["has_upstream"] = int(bool(ups))
        df["up_rise_1h"] = d1[ups].max(axis=1) if ups else 0.0
        df["up_rise_3h"] = d3[ups].max(axis=1) if ups else 0.0
        df["log_drainage_area"] = np.log1p(g.drainage_area_sqmi) if pd.notna(g.drainage_area_sqmi) else np.nan
        df["hour_sin"] = np.sin(2 * np.pi * hour / 24)
        df["hour_cos"] = np.cos(2 * np.pi * hour / 24)
        df["month_sin"] = np.sin(2 * np.pi * local.month / 12)
        df["month_cos"] = np.cos(2 * np.pi * local.month / 12)
        if with_targets:
            raw = stage15[sid].reindex(idx)
            for k in horizons:
                df[f"target_{k}h"] = (raw.shift(-k * STEPS_PER_H) - s).astype("float32")
        rows.append(df)
    out = pd.concat(rows)
    out.index.name = "time"
    rain_cols = [f"rain_{w}h" for w in RAIN_WINDOWS] + ["rain_max_1h_nearby"]
    out[rain_cols] = out[rain_cols].fillna(0.0)
    fl = out.select_dtypes("float64").columns
    out[fl] = out[fl].astype("float32")
    return out.reset_index()
