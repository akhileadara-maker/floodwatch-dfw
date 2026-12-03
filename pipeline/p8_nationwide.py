"""Round 2, item 1: does the DFW-trained model work somewhere else, WITHOUT retraining?

Run:  .venv/bin/python pipeline/p8_nationwide.py kerr        (July 4, 2025 Guadalupe River flood)
      .venv/bin/python pipeline/p8_nationwide.py milwaukee   (Aug 9-10, 2025 Milwaukee flood)

What it does, for the region's bounding box (config.REGIONS):
 1. Finds every stream gauge with 15-minute gage height (same rules as Phase 1).
 2. Downloads ONLY the event window plus the 8 days before it (the model's
    features need 7 days of history).
 3. Checks which gauges kept reporting through the flood (gaps, early stops).
 4. Gets hourly rain from the nearest airport weather stations (ASOS).
 5. Builds features with the SAME code as DFW and runs the DFW-trained models.
    Nothing is refit: not the model, not the scaler, nothing.
 6. Scores warnings exactly like the Aug 2022 backtest.

THRESHOLD: in DFW the threshold is each gauge's 99.5th percentile over years of
training data. Here we only download two weeks, so there is no history to take a
percentile of. We use each gauge's official NWS flood stage instead: from the NWS
National Water Prediction Service (nws_stages.py), or if NWS has no forecast
point there, the flood stage stored in the USGS metadata. A datum check compares
crests NWS recorded during the event with the USGS peak. Gauges with no flood
stage at all get forecasts but no warning score.

Outputs (in outputs/):
  p8_<region>_gauges.csv        every gauge: did it keep reporting? peak? flood stage?
  p8_<region>_summary.json      warnings, misses, lead times, false alarms, forecast error
  p8_<region>_hydrographs.png   real level vs forecasts for the gauges that rose most
"""
import json
import sys

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import rain_asos
import usgs
from config import HORIZONS, NLDI_API, OUTPUTS, P_STAGE, PROCESSED, REGIONS
from features import build_features
import nws_stages
from p1_gauges import nws_flood_stage
from p2_rain_crossings import SNAP_M, min_dist_m
from p3_download_history import to_hourly_stage
from p5_backtest import MODEL_NAMES, predict_stages, score_gauge, summarize
from p6_export_app import clean
from config import ROOT
from features15 import FEATURES15, build_features15, to_15min
from scoring15 import score_gauge_precise, summarize_precise

LOOKBACK_DAYS = 8
RAIN_SEARCH_PAD = 0.5   # degrees: also look for airports just outside the box


def upstream_vertices(site_id, km=30):
    """River lines upstream of a gauge (NLDI), as an array of (lon, lat) points."""
    try:
        d = usgs.get_json(f"{NLDI_API}/linked-data/nwissite/{site_id}/navigation/UT/flowlines",
                          {"distance": km, "f": "json"})
    except Exception:
        return np.empty((0, 2))
    pts = []
    for f in d.get("features", []):
        g = f["geometry"]
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for line in lines:
            pts.extend(line)
    return np.array(pts)[:, :2] if pts else np.empty((0, 2))


def find_gauges(bbox, start, end):
    series = usgs.find_series(P_STAGE, bbox)
    meta = pd.DataFrame([{"site_id": s["monitoring_location_id"], "begin": s["begin"], "end": s["end"],
                          "primary": s["primary"], "nws_flood_stage_ft": nws_flood_stage(s["thresholds"])}
                         for s in series])
    meta = meta.sort_values("primary", key=lambda c: c != "Primary").drop_duplicates("site_id")
    # Only series that were running during the window
    meta = meta[(pd.to_datetime(meta.begin, utc=True, format="ISO8601") < end)
                & (pd.to_datetime(meta.end, utc=True, format="ISO8601") > start)]
    locs = usgs.monitoring_locations(meta.site_id.tolist())
    g = meta.merge(locs, on="site_id")
    return g[g.site_type == "Stream"].reset_index(drop=True)


def gauge_health(s15, ev_start, ev_end):
    """Did this gauge keep reporting through the flood?"""
    expected = int((ev_end - ev_start) / pd.Timedelta(minutes=15))
    w = s15[(s15.index >= ev_start) & (s15.index < ev_end)].dropna() if len(s15) else s15
    if w.empty:
        return {"readings": 0, "expected": expected, "max_gap_h": None, "last_reading": None,
                "peak_ft": None, "peak_time": None, "status": "no data during event"}
    times = pd.Series(w.index)
    gaps = times.diff().dt.total_seconds() / 3600
    # include the gap from the last reading to the end of the window
    tail_gap = (ev_end - w.index.max()).total_seconds() / 3600
    max_gap = float(max(gaps.max() if len(gaps) > 1 else 0, tail_gap))
    status = "kept reporting" if max_gap < 2 else (
        "stopped reporting" if tail_gap >= 2 else "gap during event")
    return {"readings": len(w), "expected": expected, "max_gap_h": round(max_gap, 2),
            "last_reading": w.index.max().strftime("%Y-%m-%dT%H:%MZ"),
            "peak_ft": float(w.max()), "peak_time": w.idxmax().strftime("%Y-%m-%dT%H:%MZ"),
            "status": status}


def main(region):
    reg = REGIONS[region]
    bbox = reg["bbox"]
    ev_start, ev_end = (pd.Timestamp(x) for x in reg["event"])
    start = ev_start - pd.Timedelta(days=LOOKBACK_DAYS)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    print(f"== {reg['name']}: event {ev_start} to {ev_end} (download from {start})")

    gauges = find_gauges(bbox, start, ev_end)
    nws = nws_stages.flood_stages(bbox)
    gauges = gauges.merge(nws[["site_id", "nws_lid", "action_ft", "flood_stage_ft", "moderate_ft", "major_ft"]],
                          on="site_id", how="left")
    gauges["flood_stage_source"] = np.where(gauges.flood_stage_ft.notna(), "NWS NWPS",
                                            np.where(gauges.nws_flood_stage_ft.notna(), "USGS metadata", "none"))
    gauges["nws_flood_stage_ft"] = gauges.flood_stage_ft.fillna(gauges.nws_flood_stage_ft)
    print(f"Stream gauges with gage height running in the window: {len(gauges)} "
          f"({gauges.nws_flood_stage_ft.notna().sum()} have an NWS flood stage)")

    s15, health = {}, []
    for g in gauges.itertuples():
        s = usgs.continuous(g.site_id, P_STAGE, start.strftime(fmt), ev_end.strftime(fmt), chunk_days=30)
        if len(s):
            s15[g.site_id] = s
        h = gauge_health(s, ev_start, ev_end)
        health.append({"site_id": g.site_id, "name": g.name, "drainage_area_sqmi": g.drainage_area_sqmi,
                       "nws_flood_stage_ft": g.nws_flood_stage_ft, "flood_stage_source": g.flood_stage_source,
                       "nws_lid": g.nws_lid, **h})
    health = pd.DataFrame(health)
    if health.peak_ft.notna().any():
        health["above_flood_stage"] = health.peak_ft >= health.nws_flood_stage_ft
    health.to_csv(OUTPUTS / f"p8_{region}_gauges.csv", index=False)
    dc = nws_stages.datum_check(nws, s15, start, ev_end)
    dc.to_csv(OUTPUTS / f"p8_{region}_datum_check.csv", index=False)
    print("Datum check (NWS crest vs USGS peak):\n" + (dc.to_string(index=False) if len(dc) else "  no NWS crests in window"))
    print(health[["site_id", "name", "nws_flood_stage_ft", "peak_ft", "peak_time", "max_gap_h", "status"]]
          .to_string(index=False))

    # ---- Rain: nearest airport stations ---------------------------------------
    pad = (bbox[0] - RAIN_SEARCH_PAD, bbox[1] - RAIN_SEARCH_PAD, bbox[2] + RAIN_SEARCH_PAD, bbox[3] + RAIN_SEARCH_PAD)
    rg = rain_asos.stations(reg["asos_network"], pad, cache_name=f"stations_{region}.csv")
    rain = {sid: rain_asos.hourly(sid, start, ev_end) for sid in rg.site_id}
    rain = pd.DataFrame(rain)
    totals = rain[(rain.index > ev_start) & (rain.index <= ev_end)].sum(min_count=1).round(2)
    over4 = int((rain > 4.0).sum().sum())
    print(f"Airport rain stations: {len(rg)}; event totals (in):\n{totals.to_string()}")

    # ---- Same feature code + same DFW models ----------------------------------
    stage = pd.DataFrame({sid: to_hourly_stage(s) for sid, s in s15.items()})
    idx = pd.date_range(stage.index.min(), stage.index.max(), freq="1h")
    stage = stage.reindex(idx)
    rain = rain.reindex(idx).where(lambda r: r <= 4.0)   # same sensor-error rule as DFW
    gauges = gauges[gauges.site_id.isin(stage.columns)].reset_index(drop=True)
    nets = {sid: upstream_vertices(sid) for sid in gauges.site_id}
    ups = {a.site_id: [b.site_id for b in gauges.itertuples() if b.site_id != a.site_id
                       and len(nets[a.site_id]) and min_dist_m(b.lon, b.lat, nets[a.site_id]) <= SNAP_M]
           for a in gauges.itertuples()}
    df = build_features(stage, rain, gauges, rg, ups)
    ev = df[(df.time >= ev_start) & (df.time < ev_end)].dropna(subset=["stage"]).copy()
    models = joblib.load(PROCESSED / "models.joblib")
    preds = predict_stages(ev, models)
    for name in MODEL_NAMES:
        ev[f"{name}_max"] = preds[name].max(axis=1)
        for i, k in enumerate(HORIZONS):
            ev[f"{name}_{k}h"] = preds[name][:, i]

    # ---- Forecast error (all gauges, all hours with a known future level) ------
    err = {}
    for name in MODEL_NAMES:
        e = {}
        for i, k in enumerate(HORIZONS):
            truth = ev.stage + ev[f"target_{k}h"]
            ok = truth.notna()
            e[f"{k}h_all"] = round(float(np.sqrt(np.mean((ev.loc[ok, f"{name}_{k}h"] - truth[ok]) ** 2))), 3)
            fs = ev.site_id.map(gauges.set_index("site_id").nws_flood_stage_ft)
            hw = ok & (truth >= fs)
            e[f"{k}h_above_flood_stage"] = (round(float(np.sqrt(np.mean((ev.loc[hw, f"{name}_{k}h"] - truth[hw]) ** 2))), 3)
                                            if hw.any() else None)
            e[f"{k}h_n_above_flood_stage"] = int(hw.sum())
        err[MODEL_NAMES[name]] = e

    # ---- Warnings vs NWS flood stage -------------------------------------------
    thr = gauges.set_index("site_id").nws_flood_stage_ft.dropna()
    results = []
    for sid, g in ev.groupby("site_id"):
        if sid not in thr:
            continue
        g = g.sort_values("time")
        for name in MODEL_NAMES:
            warn = (g.stage < thr[sid]) & (g[f"{name}_max"] >= thr[sid])
            r = score_gauge(pd.DatetimeIndex(g.time), g.stage.values, warn.values, thr[sid])
            r.update({"site_id": sid, "model": name})
            results.append(r)
    res = pd.DataFrame(results)
    res.to_csv(OUTPUTS / f"p8_{region}_gauge_results.csv", index=False)
    summ = summarize(res) if len(res) else pd.DataFrame()
    print("\nWARNINGS vs NWS flood stage:\n" + summ.to_string(index=False))
    gb = res[res.model == "gbm"]

    def readings_before(sid, onset):
        """How many 15-min readings existed in the 3 hours before an onset?
        Few or none = the gauge itself went quiet, so no model could have warned from it."""
        T = pd.Timestamp(onset)
        s = s15[sid]
        return int(s[(s.index > T - pd.Timedelta(hours=3)) & (s.index <= T - pd.Timedelta(hours=1))].notna().sum())

    per_gauge = [{"site_id": r.site_id, "name": gauges.set_index("site_id").name[r.site_id],
                  "onsets_utc": r.onsets, "leads_h": r.leads_h, "false_alarms": int(r.n_false_alarms),
                  "readings_in_3h_to_1h_before_each_onset": [readings_before(r.site_id, o) for o in r.onsets]}
                 for r in gb.itertuples() if r.n_onsets or r.n_false_alarms]

    # ---- HEADLINE model (Round 2): 15-minute steps, f chosen on DFW validation ------
    # Same model file and rule the live system uses; nothing refit for this region.
    settings = json.loads((ROOT / "data" / "live" / "settings.json").read_text())
    m15, F = joblib.load(ROOT / settings["model_file"]), settings["warning_f"]
    grid15 = pd.date_range(start + pd.Timedelta(minutes=15), ev_end, freq="15min")
    wide15 = pd.DataFrame({sid: to_15min(s).reindex(grid15) for sid, s in s15.items() if sid in set(gauges.site_id)})
    f15 = build_features15(wide15, rain, gauges, rg, ups, with_targets=False)
    h15 = f15[(f15.time >= ev_start) & (f15.time < ev_end)].dropna(subset=["stage"]).reset_index(drop=True)
    for k in (1, 2, 3):
        h15[f"p{k}"] = h15.stage + m15[k].predict(h15[FEATURES15])
    h15["pmax"] = h15[["p1", "p2", "p3"]].max(axis=1)
    h15["base"] = h15.stage - h15.stage_above_7d_min
    h15["warn"] = False
    res15, res_hourly_precise = [], []
    for sid, g in h15.groupby("site_id"):
        if sid not in thr:
            continue
        trig = thr[sid] - F * (thr[sid] - g.base).clip(lower=0)
        w = (g.stage < thr[sid]) & (g.pmax >= trig)
        h15.loc[g.index, "warn"] = w
        r = score_gauge_precise(pd.DatetimeIndex(g.time), w.values, s15[sid], thr[sid], ev_start, ev_end, step_min=15)
        r.update({"site_id": sid, "name": gauges.set_index("site_id").name[sid],
                  "readings_in_3h_to_1h_before_each_onset": [readings_before(sid, o) for o in r["onsets"]]})
        res15.append(r)
        gh = ev[ev.site_id == sid].sort_values("time")      # Round 1 hourly model, same precise scoring
        wh = (gh.stage < thr[sid]) & (gh.gbm_max >= thr[sid])
        res_hourly_precise.append(score_gauge_precise(pd.DatetimeIndex(gh.time), wh.values, s15[sid], thr[sid],
                                                      ev_start, ev_end, step_min=60))
    headline = {"model": settings["model"], "warning_f": F, "warnings": summarize_precise(res15),
                "per_gauge": [r for r in res15 if r["n_onsets"] or r["n_false_alarms"]],
                "round1_hourly_model_same_scoring": summarize_precise(res_hourly_precise)}
    print("\nHEADLINE (15-min) model vs NWS flood stage:", json.dumps(headline["warnings"]),
          "\nRound 1 hourly model, same scoring:", json.dumps(headline["round1_hourly_model_same_scoring"]))

    summary = {"region": reg["name"], "bbox": bbox, "event_utc": [str(ev_start), str(ev_end)],
               "headline_15min": headline,
               "downloaded_from_utc": str(start), "stream_gauges": int(len(health)),
               "gauges_with_event_data": int((health.readings > 0).sum()),
               "gauges_with_nws_flood_stage": int(health.nws_flood_stage_ft.notna().sum()),
               "flood_stage_sources": health.flood_stage_source.value_counts().to_dict(),
               "datum_check": dc.to_dict("records"),
               "gauge_status_counts": health.status.value_counts().to_dict(),
               "gauges_scored_for_warnings": int(res.site_id.nunique()) if len(res) else 0,
               "rain_stations": rg.site_id.tolist(), "rain_event_totals_in": totals.to_dict(),
               "rain_values_over_4in_per_h_removed": over4,
               "warnings": summ.to_dict("records"), "gbm_per_gauge": per_gauge,
               "forecast_rmse_ft": err}
    (OUTPUTS / f"p8_{region}_summary.json").write_text(json.dumps(clean(summary), indent=1, default=str, allow_nan=False))
    print("\nForecast RMSE (ft):", json.dumps(err, indent=1))
    hydrographs(region, reg, h15, gauges, thr, s15, health)


def hydrographs(region, reg, ev, gauges, thr, s15, health, n=6):
    """Real level (gaps show) vs the HEADLINE model's forecasts (15-min steps)."""
    names = gauges.set_index("site_id").name
    rise = {sid: (s.max() - s.iloc[: 4 * 24 * 7].median()) for sid, s in s15.items() if len(s)}
    # Gauges WITH a flood stage first (those are the ones scored), biggest rise first
    order = sorted(rise, key=lambda s: (s not in thr, -rise[s]))
    picks = [s for s in order if s in set(ev.site_id)][:n]
    tz = reg["tz"]
    fig, axes = plt.subplots(len(picks), 1, figsize=(12, 2.5 * len(picks)), sharex=True)
    for ax, sid in zip(np.atleast_1d(axes), picks):
        g = ev[ev.site_id == sid].sort_values("time")
        t = pd.DatetimeIndex(g.time).tz_convert(tz)
        raw = s15[sid]
        raw = raw[(raw.index >= g.time.min()) & (raw.index <= g.time.max())]
        # Where readings are more than 30 minutes apart, insert a blank point so the
        # line BREAKS instead of drawing a misleading straight line across the gap.
        raw = raw.dropna()
        gap_at = raw.index[1:][np.diff(raw.index.values) > np.timedelta64(30, "m")]
        raw = pd.concat([raw, pd.Series(np.nan, index=gap_at - pd.Timedelta(minutes=1))]).sort_index()
        ax.plot(raw.index.tz_convert(tz), raw.values, color="black", lw=1.8, label="Actual level (gaps = no data)")
        steps = pd.date_range(g.time.min(), g.time.max(), freq="15min")
        gg = g.set_index("time").reindex(steps)
        th = steps.tz_convert(tz)
        ax.plot(th + pd.Timedelta(hours=1), gg["p1"], color="#fd8d3c", lw=1.1, ls="--", label="Forecast made 1 h earlier")
        ax.plot(th + pd.Timedelta(hours=3), gg["p3"], color="#a63603", lw=1.1, ls=":", label="Forecast made 3 h earlier")
        if sid in thr:
            ax.axhline(thr[sid], color="#de2d26", lw=1, label="NWS flood stage")
            for tt in t[g.warn.values.astype(bool)]:
                ax.axvspan(tt, tt + pd.Timedelta(minutes=15), color="#fdae6b", alpha=0.45, lw=0)
        st = health.set_index("site_id").status.get(sid, "")
        ax.set_title(f"{names[sid]}  [{st}]", fontsize=10, loc="left")
        ax.set_ylabel("ft")
        ax.grid(alpha=0.3)
    np.atleast_1d(axes)[0].legend(fontsize=8, loc="upper left")
    np.atleast_1d(axes)[-1].set_xlabel(f"Local time ({tz}). Orange = warning active. "
                                       "Model trained only on DFW, not refit.")
    fig.suptitle(f"{reg['name']}: DFW-trained headline model (15-minute steps), no retraining", fontsize=12)
    fig.tight_layout()
    fig.savefig(OUTPUTS / f"p8_{region}_hydrographs.png", dpi=140)
    print(f"Saved outputs/p8_{region}_hydrographs.png")


if __name__ == "__main__":
    main(sys.argv[1])
