"""Feature engineering shared by training, the backtest, and live prediction.

Using ONE function everywhere guarantees the model sees features computed the
same way in training and in real use.

THE LEAKAGE RULE: every feature at time t uses only data from time t or earlier.
- All tables are hourly and labeled by the END of the hour (the value at 14:00
  is the reading at 14:00, or the rain that fell 13:00-14:00).
- `.rolling(n)` looks backward only. `.shift(k)` with k > 0 looks backward.
- `.ffill()` copies an OLD value forward in time, never a future one back.
- The only thing that looks forward is the TARGET (shift(-k)), and the target
  is never used as an input.
"""
import numpy as np
import pandas as pd

RAIN_WINDOWS = [1, 3, 6, 24, 72]  # hours
FEATURES = [
    "stage_above_7d_min",          # how high the water is vs. its recent low (ft)
    "rise_1h", "rise_3h", "rise_6h",  # rate of rise (ft over the last 1/3/6 hours)
    *[f"rain_{w}h" for w in RAIN_WINDOWS],  # rain totals near the gauge (in)
    "rain_max_1h_nearby",          # heaviest 1-hour rain at any nearby rain gauge (in)
    "up_rise_1h", "up_rise_3h",    # biggest rise at any upstream gauge (ft)
    "has_upstream",                # 1 if this gauge has an upstream gauge
    "log_drainage_area",           # big rivers rise slowly, small creeks fast
    "hour_sin", "hour_cos",        # time of day (local), as a circle
    "month_sin", "month_cos",      # season, as a circle
]


def nearest_rain_gauges(gauges, rain_gauges, k=3):
    """For each stream gauge, the k closest rain gauges and inverse-distance weights."""
    out = {}
    for g in gauges.itertuples():
        d = np.hypot((rain_gauges.lon - g.lon) * np.cos(np.radians(g.lat)), rain_gauges.lat - g.lat) * 111
        idx = np.argsort(d.values)[:k]
        out[g.site_id] = (rain_gauges.site_id.values[idx], 1 / np.maximum(d.values[idx], 1.0))
    return out


def gauge_rain(rain_wide, ids, w):
    """Weighted average of hourly rain at a few rain gauges, skipping any that are missing.
    (A weighted average that ignores NaNs: divide by the weights that were present.)"""
    cols = [c for c in ids if c in rain_wide.columns]
    if not cols:
        return pd.Series(np.nan, index=rain_wide.index), pd.Series(np.nan, index=rain_wide.index)
    ww = pd.Series(w, index=ids)[cols]
    r = rain_wide[cols]
    num = (r * ww).sum(axis=1, min_count=1)
    den = r.notna().mul(ww).sum(axis=1).replace(0, np.nan)
    return num / den, r.max(axis=1)


def build_features(stage_wide, rain_wide, gauges, rain_gauges, upstream, horizons=(1, 2, 3),
                   with_targets=True):
    """Turn wide hourly tables into one long table: one row per (gauge, hour).

    stage_wide : hourly gage height, columns = stream gauge IDs
    rain_wide  : hourly rain, columns = rain gauge IDs
    upstream   : dict gauge_id -> list of upstream gauge IDs
    """
    stage = stage_wide.sort_index().ffill(limit=3)   # fill short sensor gaps from the PAST only
    near = nearest_rain_gauges(gauges, rain_gauges)
    rise1 = stage.diff(1)
    rise3 = stage.diff(3)
    local = stage.index.tz_convert("America/Chicago")
    hour = local.hour + local.minute / 60
    rows = []
    for g in gauges.itertuples():
        sid = g.site_id
        if sid not in stage.columns:
            continue
        s = stage[sid]
        df = pd.DataFrame(index=stage.index)
        df["site_id"] = sid
        df["stage"] = s
        # 7-day running minimum = rough "normal" level. min_periods lets it start early.
        df["stage_above_7d_min"] = s - s.rolling(24 * 7, min_periods=24).min()
        df["rise_1h"] = s.diff(1)
        df["rise_3h"] = s.diff(3)
        df["rise_6h"] = s.diff(6)
        r, rmax = gauge_rain(rain_wide.reindex(stage.index), *near[sid])
        for w in RAIN_WINDOWS:
            df[f"rain_{w}h"] = r.rolling(w, min_periods=1).sum()
        df["rain_max_1h_nearby"] = rmax
        ups = [u for u in upstream.get(sid, []) if u in stage.columns]
        df["has_upstream"] = int(bool(ups))
        df["up_rise_1h"] = rise1[ups].max(axis=1) if ups else 0.0
        df["up_rise_3h"] = rise3[ups].max(axis=1) if ups else 0.0
        df["log_drainage_area"] = np.log1p(g.drainage_area_sqmi) if pd.notna(g.drainage_area_sqmi) else np.nan
        df["hour_sin"] = np.sin(2 * np.pi * hour / 24)
        df["hour_cos"] = np.cos(2 * np.pi * hour / 24)
        df["month_sin"] = np.sin(2 * np.pi * local.month / 12)
        df["month_cos"] = np.cos(2 * np.pi * local.month / 12)
        if with_targets:
            for k in horizons:
                # TARGET: how much the stage will CHANGE over the next k hours.
                # Uses the raw (not forward-filled) future reading, so we never
                # train on a made-up value.
                df[f"target_{k}h"] = stage_wide[sid].reindex(stage.index).shift(-k) - s
        rows.append(df)
    out = pd.concat(rows)
    out.index.name = "time"
    # Missing rain (no nearby gauge reporting) -> 0, documented in REVIEW.md
    rain_cols = [f"rain_{w}h" for w in RAIN_WINDOWS] + ["rain_max_1h_nearby"]
    out[rain_cols] = out[rain_cols].fillna(0.0)
    return out.reset_index()
