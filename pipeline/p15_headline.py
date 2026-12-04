"""Round 2: backtest of the NEW headline model (15-minute steps), chosen on
2024-25 validation in p12_experiments.py (validation CSI 0.467 vs 0.393 for the
Round 1 hourly model). The Aug 2022 numbers below are reported as they come out,
even where they are worse than Round 1's.

Warning rule (sensitivity f chosen on validation, outputs/p12_tune15.json):
    warn if level now < threshold and max forecast (1-3 h) >= threshold - f * (threshold - 7-day low)
Scoring is minute-precise (scoring15.py): onsets from 15-minute readings, lead =
onset minus the time the warning was issued.

Also: a strict leakage check for this model (trained, cleaned and thresholded
with data before Aug 10, 2022 only), crossing-level results, charts, and the
15-minute replay states for the app.

Run:  .venv/bin/python pipeline/p15_headline.py
Outputs: outputs/p15_headline.json, p15_gauge_results.csv, p15_crossing_results.csv,
         p15_hydrographs.png, p15_lead_times.png; data/processed/event_states15.parquet
"""
import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import EVENT_END, EVENT_START, HOLDOUT_START, OUTPUTS, PROCESSED
from features15 import FEATURES15, build_features15, to_15min
from p4_model import make_gbm
from p6_export_app import clean
from p12_experiments import WINDOWS, build_dataset15, split_rows
from scoring15 import load_stage15, score_gauge_precise, summarize_precise

F = json.loads((OUTPUTS / "p12_tune15.json").read_text())["chosen_f"]
HYDRO = ["USGS-08057200", "USGS-08050100", "USGS-08061540", "USGS-08057000", "USGS-08049700", "USGS-08056500"]


def predict(rows, models):
    rows = rows.reset_index(drop=True).copy()
    for k in (1, 2, 3):
        rows[f"p{k}"] = rows.stage + models[k].predict(rows[FEATURES15])
    rows["pmax"] = rows[["p1", "p2", "p3"]].max(axis=1)
    rows["base"] = rows.stage - rows.stage_above_7d_min
    return rows


def warn_rule(g, thr):
    trig = thr - F * (thr - g.base).clip(lower=0)
    return (g.stage < thr) & (g.pmax >= trig)


def score(rows, thr, s15, window):
    res = []
    for sid, g in rows.groupby("site_id"):
        if sid not in thr or sid not in s15:
            continue
        g = g.sort_values("time")
        r = score_gauge_precise(pd.DatetimeIndex(g.time), warn_rule(g, thr[sid]).values, s15[sid], thr[sid],
                                window[0], window[1], step_min=15)
        r["site_id"] = sid
        res.append(r)
    return res


def strict_check(s15):
    """15-minute model, cleaning and thresholds all from data before Aug 10, 2022."""
    from p3_build_dataset import label_split
    thr_s = pd.read_csv(PROCESSED / "thresholds_strict.csv").set_index("site_id")["threshold_ft"].dropna()
    gauges = pd.read_csv(PROCESSED / "gauges.csv")
    gauges = gauges[gauges.site_id.isin(thr_s.index)].reset_index(drop=True)
    hourly = pd.read_parquet(PROCESSED / "dataset_strict.parquet", columns=["time", "site_id", "stage"])
    idx = pd.date_range("2015-01-01T00:15:00Z", "2025-11-01T00:00:00Z", freq="15min")
    raw = load_stage15(gauges.site_id)
    wide = pd.DataFrame({sid: to_15min(s).reindex(idx) for sid, s in raw.items()})
    hw = hourly.pivot(index="time", columns="site_id", values="stage")
    removed = hw.isna().reindex(idx, method="bfill").fillna(False).astype(bool)   # strict cleaning mask
    wide = wide.mask(removed.reindex(columns=wide.columns, fill_value=False))
    rain = pd.read_parquet(PROCESSED / "rain_hourly.parquet").where(lambda r: r <= 4.0)
    qc = pd.read_csv(OUTPUTS / "p3_rain_station_qc.csv", index_col=0)      # already pre-2022 only
    rain = rain[qc.index[qc.kept]]
    rg = pd.read_csv(PROCESSED / "rain_gauges.csv")
    rg = rg[rg.site_id.isin(rain.columns)].reset_index(drop=True)
    ups = json.loads((PROCESSED / "upstream.json").read_text())
    ds = build_features15(wide, rain, gauges, rg, ups)
    ds["split"] = label_split(ds["time"])
    tr = ds[(ds.time < pd.Timestamp(HOLDOUT_START)) & (ds.split == "train")]
    models = {k: make_gbm().fit(tr.dropna(subset=[f"target_{k}h", "stage"])[FEATURES15],
                                tr.dropna(subset=[f"target_{k}h", "stage"])[f"target_{k}h"]) for k in (1, 2, 3)}
    out = {}
    for name, rows in split_rows(ds).items():
        out[name] = summarize_precise(score(predict(rows, models), thr_s, s15, WINDOWS[name]))
    return out


def main():
    df = build_dataset15()
    models = joblib.load(PROCESSED / "models_15min.joblib")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()
    gauges = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    s15 = load_stage15(thr.index)
    parts = split_rows(df)
    ev = predict(parts["test"], models)
    val = predict(parts["validation"], models)
    res_ev = score(ev, thr, s15, WINDOWS["test"])
    res_val = score(val, thr, s15, WINDOWS["validation"])
    years = (WINDOWS["validation"][1] - WINDOWS["validation"][0]) / pd.Timedelta(days=365.25)
    sv = summarize_precise(res_val)
    sv["false_alarms_per_gauge_year"] = round(sv["false_alarms"] / (len(res_val) * years), 2)
    pd.DataFrame(res_ev).assign(name=lambda d: d.site_id.map(gauges.name)).to_csv(OUTPUTS / "p15_gauge_results.csv", index=False)
    hourly = json.loads((OUTPUTS / "p12_baseline.json").read_text())

    # ---- crossing level (each crossing inherits its gauge's first onset) --------
    cx = pd.read_csv(PROCESSED / "crossings.csv")
    by = {r["site_id"]: r for r in res_ev}
    cx["gauge_flooded"] = cx.gauge_id.map(lambda s: bool(by.get(s, {}).get("n_onsets")))
    cx["lead_min"] = cx.gauge_id.map(lambda s: by[s]["leads_min"][0] if s in by and by[s]["leads_min"] else None)
    cx.to_csv(OUTPUTS / "p15_crossing_results.csv", index=False)
    tr_ = cx[cx.match_quality.isin(["good", "fair"]) & cx.gauge_flooded]

    # ---- same model, official NWS flood stage instead of the 99.5th percentile ----
    import nws_stages
    from config import BBOX
    nws = nws_stages.flood_stages(BBOX).set_index("site_id").flood_stage_ft
    fs = nws.reindex(thr.index).fillna(gauges.nws_flood_stage_ft.reindex(thr.index)).dropna()
    nws_block = {"gauges": int(len(fs))}
    for label, th in (("p995_threshold", thr.reindex(fs.index)), ("nws_flood_stage", fs)):
        for name, rows in (("validation", val), ("test", ev)):
            nws_block[f"{label}_{name}"] = summarize_precise(score(rows[rows.site_id.isin(fs.index)], th, s15, WINDOWS[name]))
    print("NWS flood stage vs 99.5th percentile (14 gauges):", json.dumps(nws_block, indent=1))

    print("Strict check (15-minute model, pre-Aug-2022 data, cleaning and thresholds) ...", flush=True)
    strict = strict_check(s15)
    summary = {
        "model": "gradient boosting, 15-minute steps, 1-3 h, airport rain", "warning_f": F,
        "event": summarize_precise(res_ev), "validation": sv, "validation_years": round(years, 2),
        "gauges_scored": len(res_ev),
        "round1_hourly_model_same_scoring": {"event": hourly["test"]["warnings"], "validation": hourly["validation"]["warnings"]},
        "crossings": {"good_or_fair_whose_gauge_flooded": int(len(tr_)), "warned": int((tr_.lead_min > 0).sum()),
                      "lead_min_counts": tr_.lead_min.value_counts().sort_index().to_dict()},
        "strict_check": strict, "nws_flood_stage_comparison": nws_block,
        "per_gauge_event": [{"site_id": r["site_id"], "name": gauges.name.get(r["site_id"]), "onsets": r["onsets"],
                             "leads_min": r["leads_min"], "false_alarms": r["n_false_alarms"]}
                            for r in res_ev if r["n_onsets"] or r["n_false_alarms"]],
    }
    (OUTPUTS / "p15_headline.json").write_text(json.dumps(clean(summary), indent=1, default=str, allow_nan=False))
    print(json.dumps({k: summary[k] for k in ("event", "validation", "crossings", "strict_check")}, indent=1, default=str))

    # ---- replay states (every 15 min) -------------------------------------------
    e = ev.copy()
    e["thr"] = e.site_id.map(thr)
    halfway = e.base + 0.5 * (e.thr - e.base)
    trig = e.thr - F * (e.thr - e.base).clip(lower=0)
    e["state"] = np.where(e.stage >= e.thr, 3, np.where(e.pmax >= trig, 2,
                          np.where(np.maximum(e.pmax, e.stage) >= halfway, 1, 0)))
    cols = ["stage", "p1", "p2", "p3", "pmax", "thr"]
    e[cols] = e[cols].round(2)
    e[["time", "site_id"] + cols + ["state"]].to_parquet(PROCESSED / "event_states15.parquet")

    # ---- charts -----------------------------------------------------------------
    picks = [p for p in HYDRO if p in set(ev.site_id)]
    fig, axes = plt.subplots(len(picks), 1, figsize=(12, 2.6 * len(picks)), sharex=True)
    for ax, sid in zip(np.atleast_1d(axes), picks):
        g = e[e.site_id == sid].sort_values("time")
        t = pd.DatetimeIndex(g.time).tz_convert("America/Chicago")
        sl = (t >= "2022-08-21 12:00") & (t <= "2022-08-23 12:00")
        g, t = g[sl], t[sl]
        ax.plot(t, g.stage, color="black", lw=2, label="Actual level (15-min)")
        ax.plot(t + pd.Timedelta(hours=1), g.p1, color="#fd8d3c", lw=1.1, ls="--", label="Forecast made 1 h earlier")
        ax.plot(t + pd.Timedelta(hours=3), g.p3, color="#a63603", lw=1.1, ls=":", label="Forecast made 3 h earlier")
        ax.axhline(thr[sid], color="#de2d26", lw=1, label="High-water threshold")
        w = warn_rule(g, thr[sid]).values
        for tt in t[w]:
            ax.axvspan(tt, tt + pd.Timedelta(minutes=15), color="#fdae6b", alpha=0.4, lw=0)
        ax.set_title(gauges.name[sid], fontsize=10, loc="left")
        ax.set_ylabel("ft")
        ax.grid(alpha=0.3)
    np.atleast_1d(axes)[0].legend(fontsize=8, loc="upper left")
    np.atleast_1d(axes)[-1].set_xlabel("Local time (CDT). Orange shading = 15-minute steps with a warning active")
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p15_hydrographs.png", dpi=140)

    on = [r for r in res_ev if r["n_onsets"]]
    on.sort(key=lambda r: r["leads_min"][0])
    fig, ax = plt.subplots(figsize=(10, 0.34 * len(on) + 1.6))
    y = np.arange(len(on))
    ax.barh(y, [r["leads_min"][0] for r in on], color=["#e6550d" if r["leads_min"][0] > 0 else "#adb5bd" for r in on])
    for yi, r in zip(y, on):
        ax.text(r["leads_min"][0] + 2, yi, "missed" if r["leads_min"][0] <= 0 else f"{r['leads_min'][0]:.0f} min",
                va="center", fontsize=8)
    ax.set_yticks(y, [gauges.name[r["site_id"]][:42] for r in on], fontsize=8)
    ax.set_xlabel("Warning issued this many minutes before the gauge first crossed its threshold (first onset per gauge)")
    ax.set_title("Aug 2022 storm, headline model (15-minute steps): lead time per gauge")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p15_lead_times.png", dpi=150)
    print("Saved charts")


if __name__ == "__main__":
    main()
