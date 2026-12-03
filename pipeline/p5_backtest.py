"""Phase 5: replay the Aug 2022 Dallas flash flood hour by hour.

At every hour we pretend it is "now", give the model ONLY what it would have
known at that moment, and record whether it issued a warning. Then we compare
warnings with what really happened.

Definitions (also explained in REVIEW.md):
  threshold   each gauge's high-water level = the level it was above only 0.5%
              of training hours (about 44 hours a year).
  flood onset the first hour the real level crosses up through the threshold.
  warning     at hour t the level is still below threshold, but the model
              predicts it will be at/above threshold within the next 3 hours.
  lead time   onset time minus the first hour of the warning run that covered it.
  miss        an onset with no warning in the 3 hours before it.
  false alarm a run of warning hours where the level never actually reached the
              threshold within 3 hours of any of those warnings.

Run:  .venv/bin/python pipeline/p5_backtest.py
Outputs:
  outputs/p5_backtest_summary.json, p5_gauge_results.csv, p5_crossing_results.csv
  outputs/p5_backtest_hydrographs.png, p5_lead_times.png, p5_event_animation.gif
  data/processed/event_states.parquet   (used by the app's replay mode)
"""
import json
import math

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.animation import FuncAnimation, PillowWriter

from config import BBOX, EVENT_END, EVENT_START, HORIZONS, OUTPUTS, PROCESSED
from features import FEATURES
from p6_export_app import clean   # NaN -> null so the JSON is valid

MODEL_NAMES = {"persistence": "Persistence", "linear": "Linear", "gbm": "Gradient boosting",
               "gbm_strict": "Gradient boosting, strict (pre-Aug-2022 data, thresholds and cleaning)"}
MAIN = ["persistence", "linear", "gbm"]
STRICT = ["persistence", "gbm_strict"]
ONSET_GAP_H = 6   # a new flood onset needs at least 6 dry-ish hours below threshold before it


def predict_stages(rows, models, names=None):
    """Predicted future stage at +1,+2,+3 h for every model."""
    out = {}
    for name in names or MODEL_NAMES:
        p = {}
        for k in HORIZONS:
            if name == "persistence":
                delta = np.zeros(len(rows))
            else:
                delta = models[k][name].predict(rows[FEATURES])
            p[k] = rows["stage"].values + delta
        out[name] = np.column_stack([p[k] for k in HORIZONS])
    return out


def onsets(stage, thr):
    """Hours when the real level crosses up through the threshold."""
    above = stage >= thr
    res, last_above = [], None
    for t, a in above.items():
        if a:
            if last_above is None or (t - last_above) > pd.Timedelta(hours=ONSET_GAP_H):
                res.append(t)
            last_above = t
    return res


def score_gauge(times, stage, warn, thr, horizon=max(HORIZONS)):
    """Lead times, misses and false alarms for one gauge and one model."""
    stage = pd.Series(stage, index=times)
    warn = pd.Series(warn, index=times)
    ons = onsets(stage.dropna(), thr)
    leads = []
    for T in ons:
        window = warn[(warn.index >= T - pd.Timedelta(hours=horizon)) & (warn.index < T)]
        if not window.any():
            leads.append(0)  # miss
            continue
        # walk back from the latest warning hour to the start of that warning run
        t = window[window].index.max()
        while (t - pd.Timedelta(hours=1)) in warn.index and warn[t - pd.Timedelta(hours=1)]:
            t -= pd.Timedelta(hours=1)
        # Cap at the forecast horizon: a warning means "it will cross within
        # 3 h", so a warning that started earlier than that can't honestly be
        # credited with more than 3 h of lead.
        leads.append(min(int((T - t) / pd.Timedelta(hours=1)), horizon))
    # False alarms: group consecutive warning hours into runs
    false_alarms = 0
    above = stage >= thr
    run = []
    for t in list(warn.index) + [None]:
        if t is not None and warn[t]:
            run.append(t)
            continue
        if run:
            verified = any(above[(above.index > w) & (above.index <= w + pd.Timedelta(hours=horizon))].any()
                           for w in run)
            false_alarms += 0 if verified else 1
            run = []
    return {"onsets": [str(t) for t in ons], "leads_h": leads,
            "n_onsets": len(ons), "n_missed": sum(1 for l in leads if l == 0),
            "n_false_alarms": false_alarms}


def run_period(df, models, thr, names=MAIN):
    """Score every gauge/model over one period of hourly rows."""
    preds = predict_stages(df, models, names)
    results = []
    for name in names:
        df = df.assign(**{f"{name}_max": preds[name].max(axis=1)})
        for i, k in enumerate(HORIZONS):
            df = df.assign(**{f"{name}_{k}h": preds[name][:, i]})
    for sid, g in df.groupby("site_id"):
        if sid not in thr or pd.isna(thr[sid]):
            continue
        g = g.sort_values("time")
        for name in names:
            warn = (g["stage"] < thr[sid]) & (g[f"{name}_max"] >= thr[sid])
            r = score_gauge(pd.DatetimeIndex(g["time"]), g["stage"].values, warn.values, thr[sid])
            r.update({"site_id": sid, "model": name})
            results.append(r)
    return pd.DataFrame(results), df


def summarize(res, years=None):
    rows = []
    for name, r in res.groupby("model"):
        leads = [l for ls in r.leads_h for l in ls]
        caught = [l for l in leads if l > 0]
        row = {"model": MODEL_NAMES[name], "flood_onsets": len(leads),
               "warned_in_advance": len(caught), "missed": len(leads) - len(caught),
               "median_lead_h_when_warned": float(np.median(caught)) if caught else None,
               "mean_lead_h_all_onsets": float(np.mean(leads)) if leads else None,
               "false_alarms": int(r.n_false_alarms.sum())}
        if years:
            row["false_alarms_per_gauge_year"] = round(r.n_false_alarms.sum() / (r.site_id.nunique() * years), 2)
        rows.append(row)
    return pd.DataFrame(rows)


def main():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    models = joblib.load(PROCESSED / "models.joblib")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"]
    gauges = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    crossings = pd.read_csv(PROCESSED / "crossings.csv")

    # ---------------- The Aug 2022 event --------------------------------------
    ev = df[df.split == "test"].dropna(subset=["stage"]).copy()
    res, ev = run_period(ev, models, thr)
    res.to_csv(OUTPUTS / "p5_gauge_results.csv", index=False)
    event_summary = summarize(res)
    print("AUG 2022 EVENT, gauge level:\n" + event_summary.to_string(index=False))

    # ---------------- Validation period: how often does it cry wolf? ---------
    val = df[df.split == "val"].dropna(subset=["stage"]).copy()
    years = (val.time.max() - val.time.min()) / pd.Timedelta(days=365.25)
    vres, _ = run_period(val, models, thr)
    val_summary = summarize(vres, years=years)
    print(f"\nVALIDATION 2024-25 ({years:.2f} years):\n" + val_summary.to_string(index=False))

    # ---------------- STRICT CHECK (Round 2 fix) -------------------------------
    # Model, cleaning statistics AND thresholds all from before Aug 10, 2022.
    ds = pd.read_parquet(PROCESSED / "dataset_strict.parquet")
    thr_s = pd.read_csv(PROCESSED / "thresholds_strict.csv").set_index("site_id")["threshold_ft"].dropna()
    ds = ds[ds.site_id.isin(thr_s.index)]
    sres, _ = run_period(ds[ds.split == "test"].dropna(subset=["stage"]).copy(), models, thr_s, names=STRICT)
    sval = ds[ds.split == "val"].dropna(subset=["stage"]).copy()
    svres, _ = run_period(sval, models, thr_s, names=STRICT)
    syears = (sval.time.max() - sval.time.min()) / pd.Timedelta(days=365.25)
    strict_check = {"event": summarize(sres).to_dict("records"),
                    "validation": summarize(svres, years=syears).to_dict("records"),
                    "gauges_scored": int(sres.site_id.nunique())}
    sres.to_csv(OUTPUTS / "p5_strict_gauge_results.csv", index=False)
    print("\nSTRICT CHECK, Aug 2022 event:\n" + summarize(sres).to_string(index=False))
    print("STRICT CHECK, validation:\n" + summarize(svres, years=syears).to_string(index=False))

    # ---------------- Crossing level ------------------------------------------
    gbm = res[res.model == "gbm"].set_index("site_id")
    lin = res[res.model == "linear"].set_index("site_id")
    cx = crossings.copy()
    cx["gauge_flooded"] = cx.gauge_id.map(lambda s: bool(gbm.n_onsets.get(s, 0)) if pd.notna(s) else False)
    cx["gbm_lead_h"] = cx.gauge_id.map(lambda s: gbm.leads_h[s][0] if pd.notna(s) and s in gbm.index and gbm.leads_h[s] else None)
    cx["linear_lead_h"] = cx.gauge_id.map(lambda s: lin.leads_h[s][0] if pd.notna(s) and s in lin.index and lin.leads_h[s] else None)
    cx["first_onset_utc"] = cx.gauge_id.map(lambda s: gbm.onsets[s][0] if pd.notna(s) and s in gbm.index and gbm.onsets[s] else None)
    cx.to_csv(OUTPUTS / "p5_crossing_results.csv", index=False)
    trusted = cx[cx.match_quality.isin(["good", "fair"])]
    fl = trusted[trusted.gauge_flooded]
    cross_summary = {
        "crossings_total": int(len(cx)),
        "crossings_good_or_fair_match": int(len(trusted)),
        "trusted_crossings_whose_gauge_flooded": int(len(fl)),
        "trusted_flooded_warned_gbm": int((fl.gbm_lead_h > 0).sum()),
        "trusted_flooded_median_lead_gbm_h": float(fl.gbm_lead_h[fl.gbm_lead_h > 0].median()) if (fl.gbm_lead_h > 0).any() else None,
        "trusted_flooded_warned_linear": int((fl.linear_lead_h > 0).sum()),
        "lead_hist_gbm": fl.gbm_lead_h.value_counts().sort_index().to_dict(),
    }
    print("\nCROSSINGS:", json.dumps(cross_summary, indent=1, default=str))

    summary = {"event": event_summary.to_dict("records"), "validation": val_summary.to_dict("records"),
               "validation_years": round(years, 2), "crossings": cross_summary, "strict_check": strict_check,
               "gauges_scored": int(res.site_id.nunique())}
    (OUTPUTS / "p5_backtest_summary.json").write_text(json.dumps(clean(summary), indent=1, default=str, allow_nan=False))

    # ---------------- Per-gauge table (for REVIEW.md) -------------------------
    tab = res[res.model.isin(["linear", "gbm"])].pivot(index="site_id", columns="model",
                                                       values=["leads_h", "n_false_alarms"])
    tab.columns = [f"{a}_{b}" for a, b in tab.columns]
    tab["name"] = tab.index.map(gauges["name"])
    tab = tab[[c for c in ["name", "leads_h_linear", "leads_h_gbm", "n_false_alarms_linear", "n_false_alarms_gbm"]]]
    tab.to_csv(OUTPUTS / "p5_gauge_table.csv")

    # ---------------- Charts --------------------------------------------------
    hydrographs(ev, thr, gauges)
    lead_chart(res, gauges)

    # ---------------- Hourly risk states for the map + app replay -------------
    states = risk_states(ev, thr)
    states.to_parquet(PROCESSED / "event_states.parquet")
    animate(states, crossings, gauges)


def risk_states(ev, thr):
    """For each gauge-hour: 0 normal, 1 elevated, 2 warning (flood predicted), 3 flooding now.
    Uses the gradient boosting model."""
    e = ev.copy()
    e["thr"] = e.site_id.map(thr)
    base = e["stage"] - e["stage_above_7d_min"]       # recent low level
    halfway = base + 0.5 * (e["thr"] - base)
    pred = e["gbm_max"]
    state = np.where(e["stage"] >= e["thr"], 3,
             np.where(pred >= e["thr"], 2,
             np.where(np.maximum(pred, e["stage"]) >= halfway, 1, 0)))
    return pd.DataFrame({"time": e["time"], "site_id": e["site_id"], "stage": e["stage"].round(2),
                         "pred_max_3h": pred.round(2), "pred_1h": e["gbm_1h"].round(2), "pred_2h": e["gbm_2h"].round(2),
                         "pred_3h": e["gbm_3h"].round(2), "threshold": e["thr"].round(2), "state": state})


def hydrographs(ev, thr, gauges):
    picks = ["USGS-08057200", "USGS-08050100", "USGS-08061540", "USGS-08057000",
             "USGS-08049700", "USGS-08056500"]
    picks = [p for p in picks if p in set(ev.site_id)]
    fig, axes = plt.subplots(len(picks), 1, figsize=(12, 2.6 * len(picks)), sharex=True)
    for ax, sid in zip(np.atleast_1d(axes), picks):
        g = ev[ev.site_id == sid].sort_values("time")
        t = pd.DatetimeIndex(g.time).tz_convert("America/Chicago")
        sl = (t >= "2022-08-21 12:00") & (t <= "2022-08-23 12:00")
        g, t = g[sl], t[sl]
        ax.plot(t, g.stage, color="black", lw=2, label="Actual level")
        # Each forecast is drawn at the time it is ABOUT, so it lines up with the actual line:
        # the 1-hour forecast made at 3 pm is drawn at 4 pm.
        ax.plot(t + pd.Timedelta(hours=1), g["gbm_1h"], color="#fd8d3c", lw=1.2, ls="--",
                label="Boosting forecast made 1 h earlier")
        ax.plot(t + pd.Timedelta(hours=3), g["gbm_3h"], color="#a63603", lw=1.2, ls=":",
                label="Boosting forecast made 3 h earlier")
        ax.axhline(thr[sid], color="#de2d26", lw=1, label="High-water threshold")
        warn = (g.stage < thr[sid]) & (g.gbm_max >= thr[sid])
        for tt in t[warn.values]:
            ax.axvspan(tt, tt + pd.Timedelta(hours=1), color="#fdae6b", alpha=0.35, lw=0)
        ax.set_title(gauges.loc[sid, "name"], fontsize=10, loc="left")
        ax.set_ylabel("ft")
        ax.grid(alpha=0.3)
    np.atleast_1d(axes)[0].legend(fontsize=8, loc="upper left")
    np.atleast_1d(axes)[-1].set_xlabel("Local time (CDT). Orange shading = hours a warning was active")
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p5_backtest_hydrographs.png", dpi=140)


def lead_chart(res, gauges):
    r = res[res.model.isin(["linear", "gbm"]) & (res.n_onsets > 0)].copy()
    r["first_lead"] = r.leads_h.map(lambda l: l[0])
    piv = r.pivot(index="site_id", columns="model", values="first_lead").sort_values("gbm")
    fig, ax = plt.subplots(figsize=(10, 0.32 * len(piv) + 1.5))
    y = np.arange(len(piv))
    ax.barh(y + 0.2, piv["gbm"], 0.4, label="Gradient boosting", color="#e6550d")
    ax.barh(y - 0.2, piv["linear"], 0.4, label="Linear", color="#9ecae1")
    ax.set_yticks(y, [gauges.loc[s, "name"][:40] for s in piv.index], fontsize=8)
    ax.set_xlabel("Warning lead time before the gauge crossed its high-water threshold (hours; 0 = missed)")
    ax.set_xticks(range(0, max(HORIZONS) + 1))
    ax.set_title("Aug 2022 backtest: lead time at each gauge that flooded")
    ax.legend()
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p5_lead_times.png", dpi=150)


def animate(states, crossings, gauges):
    mrms = np.load(PROCESSED / "mrms_event.npz")
    rain_t = pd.DatetimeIndex(pd.to_datetime(mrms["hour_end_utc"], utc=True))
    times = pd.date_range("2022-08-21T21:00Z", "2022-08-23T03:00Z", freq="1h")  # 4 pm Aug 21 - 10 pm Aug 22 CDT
    st = states.set_index(["time", "site_id"])["state"]
    cx = crossings.dropna(subset=["gauge_id"])
    colors = np.array(["#31a354", "#fed976", "#fd8d3c", "#bd0026"])
    labels = ["Normal", "Elevated", "WARNING: flood predicted", "Flooding now"]

    fig, ax = plt.subplots(figsize=(9, 6.4))
    ax.set_xlim(BBOX[0], BBOX[2]); ax.set_ylim(BBOX[1], BBOX[3])
    ax.set_aspect(1 / math.cos(math.radians(32.85)))
    img = ax.imshow(np.zeros_like(mrms["rain_mm"][0]), extent=(mrms["lon"].min(), mrms["lon"].max(),
                    mrms["lat"].min(), mrms["lat"].max()), origin="upper", cmap="Blues", vmin=0, vmax=60, alpha=0.9)
    fig.colorbar(img, ax=ax, shrink=0.7, label="Rain in the past hour (mm, NOAA MRMS)")
    sc = ax.scatter(cx.lon, cx.lat, s=10, c="#31a354", edgecolor="none")
    for c, l in zip(colors, labels):
        ax.scatter([], [], c=c, s=25, label=l)
    ax.legend(loc="lower left", fontsize=8, title="Crossing status")
    title = ax.set_title("")

    def frame(t):
        i = rain_t.get_indexer([t])[0]
        img.set_data(np.nan_to_num(mrms["rain_mm"][i]) if i >= 0 else np.zeros_like(mrms["rain_mm"][0]))
        s = [st.get((t, g), 0) for g in cx.gauge_id]
        sc.set_color(colors[np.array(s, dtype=int)])
        title.set_text(f"FloodWatch DFW replay  {t.tz_convert('America/Chicago'):%a %b %d, %I:%M %p} CDT")
        return img, sc, title

    anim = FuncAnimation(fig, frame, frames=times, blit=False)
    anim.save(OUTPUTS / "p5_event_animation.gif", writer=PillowWriter(fps=3), dpi=90)
    print("Saved outputs/p5_event_animation.gif")


if __name__ == "__main__":
    main()
