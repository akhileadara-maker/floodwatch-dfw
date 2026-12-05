"""Round 2, item 6: lead-time experiments, each compared with the current model.

THE RULE: every comparison is decided on the 2024-25 VALIDATION years. The Aug
2022 test storm numbers are reported for each experiment, but never used to pick.
A change would become the new headline only if it beats the current model's
validation CSI (minute-precise warning score, see scoring15.py).

Experiments (run one at a time; each writes outputs/p12_<name>.json):
  baseline   the current headline model (hourly, 1-3 h, airport rain)
  step15     15-minute time steps (forecast issued every 15 min)
  horizon6   add 4, 5, 6 hour horizons (warn if any of 1..6 h crosses)
  pergauge   one model per gauge for the 6 biggest rivers, vs the pooled model
  mrms       + MRMS radar rain over each gauge's basin (span 2020-10-14 onward)
  usgsrain   + USGS rain gauges (data only from 2023 on)
  report     gather everything into outputs/p12_experiments.md and .png

Run:  .venv/bin/python pipeline/p12_experiments.py <name>
"""
import json
import sys
import time

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import EVENT_END, EVENT_START, HOLDOUT_END, HOLDOUT_START, OUTPUTS, PROCESSED
from features import FEATURES, gauge_rain, nearest_rain_gauges
from p4_model import make_gbm
from p6_export_app import clean
from scoring15 import load_stage15, score_gauge_precise, summarize_precise

VAL_START = pd.Timestamp("2024-01-01T00:00:00Z")
DATA_END = pd.Timestamp("2025-11-01T00:00:00Z")
WINDOWS = {"validation": (VAL_START, DATA_END), "test": (pd.Timestamp(EVENT_START), pd.Timestamp(EVENT_END))}


def thresholds():
    return pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()


def rmse(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    ok = ~np.isnan(a) & ~np.isnan(b)
    return float(np.sqrt(np.mean((a[ok] - b[ok]) ** 2))) if ok.any() else None


def evaluate(rows, preds, thr, s15, window, step_min=60, horizon_h=3, rmse_mask=None):
    """rows: feature rows (time, site_id, stage, target_kh); preds: {k: predicted CHANGE array}.
    Returns RMSE (all / high water) per horizon and the precise warning score."""
    rows = rows.reset_index(drop=True)
    out = {}
    tvals = rows.site_id.map(thr).values
    m = np.ones(len(rows), bool) if rmse_mask is None else np.asarray(rmse_mask)
    for k, p in preds.items():
        y = rows[f"target_{k}h"].values
        fut = rows.stage.values + y
        hi = m & (fut >= tvals)
        out[f"rmse_{k}h_all"] = rmse(p[m], y[m])
        out[f"rmse_{k}h_high"] = rmse(p[hi], y[hi])
        out[f"n_{k}h_high"] = int((hi & ~np.isnan(y)).sum())
    pmax = np.nanmax(np.column_stack([rows.stage.values + p for p in preds.values()]), axis=1)
    res = []
    for sid, g in rows.assign(pmax=pmax).groupby("site_id"):
        if sid not in thr or sid not in s15:
            continue
        g = g.sort_values("time")
        warn = (g.stage < thr[sid]) & (g.pmax >= thr[sid])
        res.append(score_gauge_precise(pd.DatetimeIndex(g.time), warn.values, s15[sid], thr[sid],
                                       window[0], window[1], horizon_h=horizon_h, step_min=step_min))
    out["warnings"] = summarize_precise(res)
    return out


def save(name, d):
    (OUTPUTS / f"p12_{name}.json").write_text(json.dumps(clean(d), indent=1, default=str, allow_nan=False))
    print(json.dumps({k: v for k, v in d.items() if k in ("validation", "test", "note")}, indent=1, default=str))


def split_rows(df):
    return {"validation": df[df.split == "val"].dropna(subset=["stage"]),
            "test": df[df.split == "test"].dropna(subset=["stage"])}


# ---------------------------------------------------------------- baseline
def run_baseline():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    models = joblib.load(PROCESSED / "models.joblib")
    thr = thresholds()
    s15 = load_stage15(thr.index)
    out = {"note": "current headline model: hourly, 1-3 h, airport rain"}
    for name, rows in split_rows(df).items():
        preds = {k: models[k]["gbm"].predict(rows[FEATURES]) for k in (1, 2, 3)}
        out[name] = evaluate(rows, preds, thr, s15, WINDOWS[name])
    save("baseline", out)


# ---------------------------------------------------------------- 15-minute steps
def build_dataset15():
    from features15 import build_features15, to_15min
    path = PROCESSED / "dataset15.parquet"
    if path.exists():
        return pd.read_parquet(path)
    from p3_build_dataset import label_split
    thr = thresholds()
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.site_id.isin(thr.index)].reset_index(drop=True)
    hourly = pd.read_parquet(PROCESSED / "dataset.parquet", columns=["time", "site_id", "stage"])
    s15 = load_stage15(gauges.site_id)
    idx = pd.date_range("2015-01-01T00:15:00Z", DATA_END, freq="15min")
    wide = pd.DataFrame({sid: to_15min(s).reindex(idx) for sid, s in s15.items()})
    # Apply the same stuck-sensor cleaning as the hourly data: blank 15-min readings in
    # any hour that the hourly cleaning removed (hourly stage NaN while raw data existed).
    hw = hourly.pivot(index="time", columns="site_id", values="stage")
    removed = hw.isna().reindex(idx, method="bfill").fillna(False).astype(bool)
    wide = wide.mask(removed.reindex(columns=wide.columns, fill_value=False))
    rain = pd.read_parquet(PROCESSED / "rain_hourly.parquet").where(lambda r: r <= 4.0)
    qc = pd.read_csv(OUTPUTS / "p3_rain_station_qc.csv", index_col=0)
    rain = rain[qc.index[qc.kept]]
    rg = pd.read_csv(PROCESSED / "rain_gauges.csv")
    rg = rg[rg.site_id.isin(rain.columns)].reset_index(drop=True)
    ups = json.loads((PROCESSED / "upstream.json").read_text())
    t0 = time.time()
    df = build_features15(wide, rain, gauges, rg, ups)
    df["split"] = label_split(df["time"])
    print(f"15-min dataset: {len(df):,} rows in {time.time() - t0:.0f}s")
    df.to_parquet(path)
    return df


def run_step15():
    from features15 import FEATURES15
    df = build_dataset15()
    thr = thresholds()
    s15 = load_stage15(thr.index)
    models = {}
    tr = df[df.split == "train"]
    for k in (1, 2, 3):
        t = tr.dropna(subset=[f"target_{k}h", "stage"])
        t0 = time.time()
        models[k] = make_gbm().fit(t[FEATURES15], t[f"target_{k}h"])
        print(f"  15-min model {k} h: {len(t):,} rows, {time.time() - t0:.0f}s", flush=True)
    joblib.dump(models, PROCESSED / "models_15min.joblib")
    out = {"note": "15-minute time steps; RMSE on on-the-hour rows so it matches the hourly model"}
    for name, rows in split_rows(df).items():
        preds = {k: models[k].predict(rows[FEATURES15]) for k in (1, 2, 3)}
        on_hour = pd.DatetimeIndex(rows.time).minute == 0
        out[name] = evaluate(rows, preds, thr, s15, WINDOWS[name], step_min=15, rmse_mask=on_hour)
    save("step15", out)


def run_tune15():
    """The warning sensitivity f was tuned (p9) for the hourly model. Tune it for the
    15-minute model too, on VALIDATION only, by CSI; then report the test storm.
        warn if forecast max >= threshold - f * (threshold - 7-day low)"""
    from features15 import FEATURES15
    df = build_dataset15()
    thr = thresholds()
    s15 = load_stage15(thr.index)
    models = joblib.load(PROCESSED / "models_15min.joblib")
    out = {"note": "f chosen on validation by CSI; test reported for the chosen f", "sweep": []}
    cache = {}
    for name, rows in split_rows(df).items():
        rows = rows.reset_index(drop=True)
        pm = np.column_stack([rows.stage.values + models[k].predict(rows[FEATURES15]) for k in (1, 2, 3)]).max(axis=1)
        cache[name] = rows.assign(pmax=pm, base=rows.stage - rows.stage_above_7d_min)
    for f in np.round(np.arange(-0.3, 0.31, 0.05), 2) + 0.0:
        for name, rows in cache.items():
            res = []
            for sid, g in rows.groupby("site_id"):
                if sid not in thr or sid not in s15:
                    continue
                g = g.sort_values("time")
                trig = thr[sid] - f * (thr[sid] - g.base).clip(lower=0)
                warn = (g.stage < thr[sid]) & (g.pmax >= trig)
                res.append(score_gauge_precise(pd.DatetimeIndex(g.time), warn.values, s15[sid], thr[sid],
                                               WINDOWS[name][0], WINDOWS[name][1], step_min=15))
            out["sweep"].append({"f": float(f), "split": name, **summarize_precise(res)})
            print(f, name, out["sweep"][-1], flush=True)
    sw = pd.DataFrame(out["sweep"])
    v = sw[sw.split == "validation"].sort_values("csi", ascending=False).iloc[0]
    out["chosen_f"] = float(v.f)
    out["validation"] = {"warnings": v.drop(["f", "split"]).to_dict()}
    out["test"] = {"warnings": sw[(sw.split == "test") & (sw.f == v.f)].iloc[0].drop(["f", "split"]).to_dict()}
    save("tune15", out)


def run_tune_hourly():
    """Same sensitivity sweep for the CURRENT hourly model, with the same minute-precise
    scoring, so the hourly and 15-minute models are compared on equal terms."""
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    models = joblib.load(PROCESSED / "models.joblib")
    thr = thresholds()
    s15 = load_stage15(thr.index)
    out = {"note": "hourly model; f chosen on validation by CSI (precise scoring)", "sweep": []}
    cache = {}
    for name, rows in split_rows(df).items():
        rows = rows.reset_index(drop=True)
        pm = np.column_stack([rows.stage.values + models[k]["gbm"].predict(rows[FEATURES]) for k in (1, 2, 3)]).max(axis=1)
        cache[name] = rows.assign(pmax=pm, base=rows.stage - rows.stage_above_7d_min)
    for f in np.round(np.arange(-0.3, 0.31, 0.05), 2) + 0.0:
        for name, rows in cache.items():
            res = []
            for sid, g in rows.groupby("site_id"):
                if sid not in thr or sid not in s15:
                    continue
                g = g.sort_values("time")
                trig = thr[sid] - f * (thr[sid] - g.base).clip(lower=0)
                warn = (g.stage < thr[sid]) & (g.pmax >= trig)
                res.append(score_gauge_precise(pd.DatetimeIndex(g.time), warn.values, s15[sid], thr[sid],
                                               WINDOWS[name][0], WINDOWS[name][1], step_min=60))
            out["sweep"].append({"f": float(f), "split": name, **summarize_precise(res)})
    sw = pd.DataFrame(out["sweep"])
    v = sw[sw.split == "validation"].sort_values("csi", ascending=False).iloc[0]
    out["chosen_f"] = float(v.f)
    out["validation"] = {"warnings": v.drop(["f", "split"]).to_dict()}
    out["test"] = {"warnings": sw[(sw.split == "test") & (sw.f == v.f)].iloc[0].drop(["f", "split"]).to_dict()}
    save("tune_hourly", out)


# ---------------------------------------------------------------- 6-hour horizon
def add_far_targets(df, ks=(4, 5, 6)):
    """target_kh for k = 4..6 from the raw hourly stage (with the same cleaning)."""
    raw = pd.read_parquet(PROCESSED / "stage_hourly.parquet")
    hw = df.pivot(index="time", columns="site_id", values="stage")
    raw = raw.reindex(index=hw.index, columns=hw.columns).where(hw.notna() | raw.reindex(index=hw.index, columns=hw.columns).isna())
    df = df.sort_values(["site_id", "time"]).reset_index(drop=True)
    for k in ks:
        fut = raw.shift(-k).stack(future_stack=True).rename(f"fut{k}")
        df = df.merge(fut, left_on=["time", "site_id"], right_index=True, how="left")
        df[f"target_{k}h"] = df[f"fut{k}"] - df.stage
        df = df.drop(columns=f"fut{k}")
    return df


def run_horizon6():
    df = add_far_targets(pd.read_parquet(PROCESSED / "dataset.parquet"))
    models = joblib.load(PROCESSED / "models.joblib")
    thr = thresholds()
    s15 = load_stage15(thr.index)
    tr = df[df.split == "train"]
    far = {}
    for k in (4, 5, 6):
        t = tr.dropna(subset=[f"target_{k}h", "stage"])
        far[k] = make_gbm().fit(t[FEATURES], t[f"target_{k}h"])
        print(f"  {k} h model trained on {len(t):,} rows", flush=True)
    out = {"note": "warning if any forecast 1..6 h ahead crosses; lead capped at 6 h; false alarm if not verified within 6 h"}
    for name, rows in split_rows(df).items():
        preds = {k: models[k]["gbm"].predict(rows[FEATURES]) for k in (1, 2, 3)}
        preds.update({k: far[k].predict(rows[FEATURES]) for k in (4, 5, 6)})
        out[name] = evaluate(rows, preds, thr, s15, WINDOWS[name], horizon_h=6)
    save("horizon6", out)


# ---------------------------------------------------------------- per-gauge models
def run_pergauge(n=6):
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    models = joblib.load(PROCESSED / "models.joblib")
    thr = thresholds()
    s15 = load_stage15(thr.index)
    g = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    big = g.loc[thr.index].drainage_area_sqmi.sort_values(ascending=False).index[:n].tolist()
    out = {"gauges": [{"site_id": s, "name": g.name[s], "drainage_area_sqmi": g.drainage_area_sqmi[s]} for s in big],
           "note": "the 6 largest drainage areas; both models scored on exactly these gauges' rows"}
    sub = df[df.site_id.isin(big)]
    own = {}
    for sid in big:
        tr = sub[(sub.site_id == sid) & (sub.split == "train")]
        own[sid] = {k: make_gbm().fit(tr.dropna(subset=[f"target_{k}h", "stage"])[FEATURES],
                                      tr.dropna(subset=[f"target_{k}h", "stage"])[f"target_{k}h"]) for k in (1, 2, 3)}
    for name, rows in split_rows(sub).items():
        rows = rows.sort_values(["site_id", "time"]).reset_index(drop=True)
        pooled = {k: models[k]["gbm"].predict(rows[FEATURES]) for k in (1, 2, 3)}
        per = {k: np.zeros(len(rows)) for k in (1, 2, 3)}
        for sid in big:
            m = (rows.site_id == sid).values
            for k in (1, 2, 3):
                per[k][m] = own[sid][k].predict(rows.loc[m, FEATURES])
        out[name] = {"pooled_model": evaluate(rows, pooled, thr, s15, WINDOWS[name]),
                     "per_gauge_models": evaluate(rows, per, thr, s15, WINDOWS[name])}
    save("pergauge", out)


# ---------------------------------------------------------------- MRMS radar rain
MRMS_START = pd.Timestamp("2020-10-15T00:00:00Z")
MRMS_LAG_H = 1   # Pass2 publication delay (~57 min, measured), rounded up to the next hourly step
MRMS_FEATURES = ["basin_rain_1h", "basin_rain_3h", "basin_rain_6h", "basin_rain_24h",
                 "basin_rain_max_1h", "local_rain_1h", "local_rain_3h"]


def add_mrms(df):
    """Radar rain features (inches) from mrms_archive.py, joined on (time, site_id).
    The MRMS file for hour ending T is labeled T, same convention as everything else."""
    m = pd.read_parquet(PROCESSED / "mrms_gauge_hourly.parquet")
    m = m.sort_values(["site_id", "time"])
    mm = 25.4
    g = m.groupby("site_id")
    m["basin_rain_1h"] = m.basin_mean_mm / mm
    for w in (3, 6, 24):
        m[f"basin_rain_{w}h"] = g.basin_mean_mm.transform(lambda s: s.rolling(w, min_periods=1).sum()) / mm
    m["basin_rain_max_1h"] = m.basin_max_mm / mm
    m["local_rain_1h"] = m.local_mean_mm / mm
    m["local_rain_3h"] = g.local_mean_mm.transform(lambda s: s.rolling(3, min_periods=1).sum()) / mm
    # REAL-TIME AVAILABILITY: NOAA publishes Pass2 about 57 minutes after the hour ends
    # (measured from the AWS bucket's file timestamps), so the hour ending at T can only
    # be used from T + 1 h. Shift the features so the backtest never uses radar early.
    m["time"] = m["time"] + pd.Timedelta(hours=MRMS_LAG_H)
    return df.merge(m[["time", "site_id"] + MRMS_FEATURES], on=["time", "site_id"], how="left")


def run_mrms():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    df = df[df.time >= MRMS_START]
    df = add_mrms(df)
    thr = thresholds()
    s15 = load_stage15(thr.index)
    tr = df[df.split == "train"]
    feats = {"same span, airport rain only": FEATURES, "same span, airport + MRMS radar": FEATURES + MRMS_FEATURES,
             "same span, MRMS radar only": [f for f in FEATURES if not f.startswith("rain_")] + MRMS_FEATURES}
    out = {"note": f"all three trained on the MRMS span only ({MRMS_START:%Y-%m-%d} to 2023-12-31, minus the "
                   "Aug 10-Sep 10 2022 holdout), so the only difference is the rain input",
           "train_rows_1h": int(tr.dropna(subset=["target_1h", "stage"]).shape[0])}
    models = {}
    for label, fs in feats.items():
        models[label] = {k: make_gbm().fit(tr.dropna(subset=[f"target_{k}h", "stage"])[fs],
                                           tr.dropna(subset=[f"target_{k}h", "stage"])[f"target_{k}h"]) for k in (1, 2, 3)}
        print(f"  trained: {label}", flush=True)
    joblib.dump(models, PROCESSED / "models_mrms.joblib")
    for name, rows in split_rows(df).items():
        out[name] = {label: evaluate(rows, {k: models[label][k].predict(rows[fs]) for k in (1, 2, 3)},
                                     thr, s15, WINDOWS[name]) for label, fs in feats.items()}
    save("mrms", out)


def run_mrms15(full_span=False):
    """Radar on the HEADLINE (15-minute) model, f tuned on validation for each model.
    full_span=False: both models trained on the MRMS span only (same data, only the rain input differs).
    full_span=True:  both trained on ALL years (2015-2023); radar is simply blank before Oct 2020
                     (gradient boosting handles blanks), so the long history is kept."""
    from features15 import FEATURES15
    df = build_dataset15()
    if not full_span:
        df = df[df.time >= MRMS_START]
    df = df.sort_values("time")
    hourly = add_mrms(pd.read_parquet(PROCESSED / "dataset.parquet", columns=["time", "site_id"]))
    hourly = hourly[hourly.time >= MRMS_START].sort_values("time")
    # each 15-min row gets the newest hourly radar features available at that moment
    df = pd.merge_asof(df, hourly, on="time", by="site_id", direction="backward",
                       tolerance=pd.Timedelta(minutes=59))
    thr = thresholds()
    s15 = load_stage15(thr.index)
    tr = df[df.split == "train"]
    span = "all years" if full_span else "same span"
    feats = {f"15-min, {span}, airport rain": FEATURES15, f"15-min, {span}, airport + MRMS radar": FEATURES15 + MRMS_FEATURES}
    if full_span:
        feats = {f"15-min, {span}, airport + MRMS radar (blank before Oct 2020)": FEATURES15 + MRMS_FEATURES}
    out = {"note": ("15-minute model trained on ALL years, radar blank before Oct 2020; compare with the headline "
                    "(p12_tune15.json)" if full_span else "15-minute models trained on the MRMS span only") +
                   "; radar lagged 1 h (real publication delay); f tuned on validation for each model",
           "validation": {}, "test": {}}
    for label, fs in feats.items():
        ms = {k: make_gbm().fit(tr.dropna(subset=[f"target_{k}h", "stage"])[fs],
                                tr.dropna(subset=[f"target_{k}h", "stage"])[f"target_{k}h"]) for k in (1, 2, 3)}
        best = None
        cache = {}
        for name, rows in split_rows(df).items():
            rows = rows.reset_index(drop=True)
            pm = np.column_stack([rows.stage.values + ms[k].predict(rows[fs]) for k in (1, 2, 3)]).max(axis=1)
            cache[name] = rows.assign(pmax=pm, base=rows.stage - rows.stage_above_7d_min)
        for f in np.round(np.arange(-0.15, 0.11, 0.05), 2) + 0.0:
            res = {}
            for name, rows in cache.items():
                rr = []
                for sid, g in rows.groupby("site_id"):
                    if sid not in thr or sid not in s15:
                        continue
                    g = g.sort_values("time")
                    trig = thr[sid] - f * (thr[sid] - g.base).clip(lower=0)
                    rr.append(score_gauge_precise(pd.DatetimeIndex(g.time), ((g.stage < thr[sid]) & (g.pmax >= trig)).values,
                                                  s15[sid], thr[sid], *WINDOWS[name], step_min=15))
                res[name] = summarize_precise(rr)
            if best is None or res["validation"]["csi"] > best[1]["validation"]["csi"]:
                best = (float(f), res)
        out["validation"][label] = {"f": best[0], "warnings": best[1]["validation"]}
        out["test"][label] = {"f": best[0], "warnings": best[1]["test"]}
        print(label, out["validation"][label], out["test"][label], flush=True)
    save("mrms15_full" if full_span else "mrms15", out)


# ---------------------------------------------------------------- USGS rain gauges
USGS_RAIN_START = pd.Timestamp("2023-01-01T00:00:00Z")
USGS_RAIN_FEATURES = ["usgs_rain_1h", "usgs_rain_3h", "usgs_rain_6h", "usgs_rain_24h", "usgs_rain_max_1h_nearby"]


def add_usgs_rain(df):
    rain = pd.read_parquet(PROCESSED / "usgs_rain_hourly.parquet")
    rg = pd.read_csv(PROCESSED / "usgs_rain_gauges.csv")
    rg = rg[rg.site_id.isin(rain.columns)].reset_index(drop=True)
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.site_id.isin(df.site_id.unique())]
    near = nearest_rain_gauges(gauges, rg, k=3)
    idx = pd.DatetimeIndex(sorted(df.time.unique()))
    rain = rain.reindex(idx)
    parts = []
    for sid in gauges.site_id:
        r, rmax = gauge_rain(rain, *near[sid])
        f = pd.DataFrame({"time": idx, "site_id": sid, "usgs_rain_1h": r.values,
                          "usgs_rain_max_1h_nearby": rmax.values})
        for w in (3, 6, 24):
            f[f"usgs_rain_{w}h"] = r.rolling(w, min_periods=1).sum().values
        parts.append(f)
    return df.merge(pd.concat(parts), on=["time", "site_id"], how="left")


def run_usgsrain():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    df = add_usgs_rain(df[df.time >= USGS_RAIN_START])
    thr = thresholds()
    s15 = load_stage15(thr.index)
    tr = df[df.split == "train"]
    feats = {"2023 only, airport rain": FEATURES, "2023 only, airport + USGS rain gauges": FEATURES + USGS_RAIN_FEATURES}
    out = {"note": "both trained on 2023 only (USGS rain data starts 2023), validated on 2024-25. "
                   "No Aug 2022 test is possible: there is no USGS rain data for it.",
           "train_rows_1h": int(tr.dropna(subset=["target_1h", "stage"]).shape[0])}
    rows = df[df.split == "val"].dropna(subset=["stage"])
    out["validation"] = {}
    for label, fs in feats.items():
        ms = {k: make_gbm().fit(tr.dropna(subset=[f"target_{k}h", "stage"])[fs],
                                tr.dropna(subset=[f"target_{k}h", "stage"])[f"target_{k}h"]) for k in (1, 2, 3)}
        out["validation"][label] = evaluate(rows, {k: ms[k].predict(rows[fs]) for k in (1, 2, 3)},
                                            thr, s15, WINDOWS["validation"])
        print(f"  done: {label}", flush=True)
    save("usgsrain", out)


# ---------------------------------------------------------------- report
def run_report():
    """One table: every experiment vs the model it competes with, on validation."""
    def load(n):
        p = OUTPUTS / f"p12_{n}.json"
        return json.loads(p.read_text()) if p.exists() else None

    rows = []

    def add(exp, label, v, t, baseline=False):
        w = v["warnings"]
        rows.append({"experiment": exp, "model": label, "is_reference": baseline,
                     "val_rmse_1h_high": v.get("rmse_1h_high"), "val_rmse_3h_high": v.get("rmse_3h_high"),
                     "val_hits": w["hits"], "val_misses": w["misses"], "val_false_alarms": w["false_alarms"],
                     "val_csi": w["csi"], "val_median_lead_min": w["median_lead_min"],
                     "test_hits": t["warnings"]["hits"] if t else None, "test_onsets": t["warnings"]["onsets"] if t else None,
                     "test_false_alarms": t["warnings"]["false_alarms"] if t else None,
                     "test_csi": t["warnings"]["csi"] if t else None,
                     "test_median_lead_min": t["warnings"]["median_lead_min"] if t else None})

    b = load("baseline")
    if b:
        add("current model", "hourly, 1-3 h, airport rain", b["validation"], b["test"], True)
    for n, label in (("step15", "15-minute steps"), ("horizon6", "1-6 h horizons")):
        d = load(n)
        if d:
            add(n, label, d["validation"], d["test"])
    d = load("tune_hourly")
    if d:
        add("tune_hourly", f"hourly, warning sensitivity f tuned on validation (f={d['chosen_f']:g})", d["validation"], d["test"])
    d = load("tune15")
    if d:
        add("tune15", f"15-minute steps, f tuned on validation (f={d['chosen_f']:g}) = NEW HEADLINE",
            d["validation"], d["test"])
    for n in ("mrms15", "mrms15_full"):
        d = load(n)
        if d:
            for i, label in enumerate(d["validation"]):
                add(n, label, d["validation"][label], d["test"][label], n == "mrms15" and i == 0)
    d = load("pergauge")
    if d:
        add("pergauge", "pooled model, 6 biggest rivers", d["validation"]["pooled_model"], d["test"]["pooled_model"], True)
        add("pergauge", "one model per gauge, 6 biggest rivers", d["validation"]["per_gauge_models"], d["test"]["per_gauge_models"])
    d = load("mrms")
    if d:
        for i, label in enumerate(d["validation"]):
            add("mrms", label, d["validation"][label], d["test"][label], i == 0)
    d = load("usgsrain")
    if d:
        for i, label in enumerate(d["validation"]):
            add("usgsrain", label, d["validation"][label], None, i == 0)
    tab = pd.DataFrame(rows)
    tab.to_csv(OUTPUTS / "p12_experiments.csv", index=False)
    fmt = lambda x: "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else (f"{x:.3f}" if isinstance(x, float) else str(x))
    lines = ["Each experiment vs the model it competes with (marked *), decided on 2024-25 validation.",
             "CSI = hits / (hits + misses + false alarms). Leads are minute-precise (scoring15.py).", "",
             "| Experiment | Model | Val RMSE 1h high | Val RMSE 3h high | Val hits | Val misses | Val false alarms | Val CSI | Val median lead (min) | Test hits / onsets | Test false alarms | Test CSI |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in tab.itertuples():
        lines.append(f"| {r.experiment} | {r.model}{' *' if r.is_reference else ''} | {fmt(r.val_rmse_1h_high)} | "
                     f"{fmt(r.val_rmse_3h_high)} | {r.val_hits} | {r.val_misses} | {r.val_false_alarms} | {fmt(r.val_csi)} | "
                     f"{fmt(r.val_median_lead_min)} | "
                     f"{'n/a' if r.test_hits is None or pd.isna(r.test_hits) else f'{int(r.test_hits)} / {int(r.test_onsets)}'} | "
                     f"{'n/a' if r.test_false_alarms is None or pd.isna(r.test_false_alarms) else int(r.test_false_alarms)} | {fmt(r.test_csi)} |")
    (OUTPUTS / "p12_experiments.md").write_text("\n".join(lines))
    print("\n".join(lines))
    fig, ax = plt.subplots(figsize=(11, 0.45 * len(tab) + 1.5))
    y = np.arange(len(tab))[::-1]
    ax.barh(y, tab.val_csi, color=np.where(tab.is_reference, "#adb5bd", "#e6550d"))
    for yi, v, lead in zip(y, tab.val_csi, tab.val_median_lead_min):
        ax.text(v + 0.005, yi, f"{v:.3f}  (median lead {lead:.0f} min)" if lead == lead and lead is not None else f"{v:.3f}",
                va="center", fontsize=8)
    ax.set_yticks(y, [f"{e}: {m}" for e, m in zip(tab.experiment, tab.model)], fontsize=8)
    ax.set_xlabel("Validation CSI (2024-25), higher is better. Gray = the model each experiment is compared with")
    ax.set_title("Lead-time experiments, decided on validation only")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p12_experiments.png", dpi=140)


if __name__ == "__main__":
    {"baseline": run_baseline, "step15": run_step15, "horizon6": run_horizon6, "pergauge": run_pergauge,
     "mrms": run_mrms, "usgsrain": run_usgsrain, "tune15": run_tune15, "tune_hourly": run_tune_hourly, "mrms15": run_mrms15, "mrms15_full": lambda: run_mrms15(full_span=True), "report": run_report}[sys.argv[1]]()
