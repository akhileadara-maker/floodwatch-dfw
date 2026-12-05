"""Round 2, item 5: how late do live readings arrive, and what does that do to warnings?

Input: data/raw/latency/polls.csv from latency_probe.py (polls of USGS
`latest-continuous` for every DFW gage-height sensor every few minutes).

Two measurements:
  data age       at each successful poll, poll time minus the time of the newest
                 reading available. This is what a live forecaster lives with: at
                 any moment, its newest data is this many minutes old.
  ingest delay   USGS `last_modified` minus reading time, for each reading we saw:
                 how long after measurement the reading entered the USGS database.
(Caution: latest-continuous shows only the NEWEST reading, so for gauges that send
readings in batches we only see the last one of each batch; data age, measured at
random moments, does not have that bias, so it is the number used below.)

Delayed backtest: a forecast built from the reading at time t can't be issued
until t + delay. The headline model's warnings are re-scored with every issue time
shifted by the median and by the 90th-percentile data age (minute-precise scoring).

Run:  .venv/bin/python pipeline/p11_latency.py
Outputs: outputs/p11_latency.json, p11_latency.png
"""
import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import OUTPUTS, PROCESSED, RAW
from features import FEATURES
from p6_export_app import clean
from p12_experiments import WINDOWS, build_dataset15, split_rows
from p15_headline import F, predict, warn_rule
from scoring15 import load_stage15, score_gauge_precise, summarize_precise


def measure():
    p = pd.read_csv(RAW / "latency" / "polls.csv")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()
    p = p[p.site_id.isin(thr.index)].copy()
    for c in ("poll_time", "obs_time", "last_modified"):
        p[c] = pd.to_datetime(p[c], utc=True, format="ISO8601")
    p["age_min"] = (p.poll_time - p.obs_time).dt.total_seconds() / 60
    # A sensor whose newest reading is more than a day old is OFFLINE, not "late":
    # count those separately so they don't distort the delay statistics.
    offline = p.groupby("site_id").age_min.min() > 24 * 60
    p_all, p = p, p[~p.site_id.map(offline)]
    first = p.sort_values("poll_time").drop_duplicates(["site_id", "obs_time"])
    first = first.assign(ingest_min=(first.last_modified - first.obs_time).dt.total_seconds() / 60)
    polls = p.poll_time.drop_duplicates().sort_values()
    q = lambda s: {"median": round(float(s.median()), 1), "p75": round(float(s.quantile(0.75)), 1),
                   "p90": round(float(s.quantile(0.9)), 1), "max": round(float(s.max()), 1), "n": int(s.size)}
    per_gauge = p.groupby("site_id").age_min.median().round(1)
    # Time actually covered by polling: intervals between consecutive polls of at most
    # 30 minutes count; longer ones are gaps (computer off / asleep) and are listed.
    step = polls.diff().dt.total_seconds() / 60
    gaps = [{"from": str(a), "to": str(b), "hours": round((b - a).total_seconds() / 3600, 1)}
            for a, b, s in zip(polls.shift(), polls, step) if s > 30]
    return p, first, {
        "successful_polls": int(polls.size), "first_poll": str(polls.min()), "last_poll": str(polls.max()),
        "hours_spanned": round((polls.max() - polls.min()).total_seconds() / 3600, 1),
        "hours_covered_by_polls": round(float(step[step <= 30].sum()) / 60, 1),
        "gaps_over_30_min": gaps,
        "gauges": int(p.site_id.nunique()),
        "gauges_offline_over_1_day": sorted(offline[offline].index.tolist()),
        "data_age_min": q(p.age_min),
        "ingest_delay_min": q(first.ingest_min.dropna()),
        "gauges_median_age_over_60_min": int((per_gauge > 60).sum()),
        "per_gauge_median_age_min": per_gauge.to_dict()}


def delayed(delays):
    """Headline 15-min model and the Round 1 hourly model, issue times shifted by each delay."""
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()
    s15 = load_stage15(thr.index)
    m15 = joblib.load(PROCESSED / "models_15min.joblib")
    parts = split_rows(build_dataset15())
    hourly = pd.read_parquet(PROCESSED / "dataset.parquet")
    mh = joblib.load(PROCESSED / "models.joblib")
    hparts = {"validation": hourly[hourly.split == "val"].dropna(subset=["stage"]),
              "test": hourly[hourly.split == "test"].dropna(subset=["stage"])}
    out = []
    for name in ("test", "validation"):
        rows = predict(parts[name], m15)
        hr = hparts[name].reset_index(drop=True)
        hr = hr.assign(pmax=np.column_stack([hr.stage + mh[k]["gbm"].predict(hr[FEATURES]) for k in (1, 2, 3)]).max(axis=1))
        for d in delays:
            shift = pd.Timedelta(minutes=d)
            r15, rh = [], []
            for sid, g in rows.groupby("site_id"):
                if sid not in thr or sid not in s15:
                    continue
                g = g.sort_values("time")
                r15.append(score_gauge_precise(pd.DatetimeIndex(g.time) + shift, warn_rule(g, thr[sid]).values,
                                               s15[sid], thr[sid], *WINDOWS[name], step_min=15))
            for sid, g in hr.groupby("site_id"):
                if sid not in thr or sid not in s15:
                    continue
                g = g.sort_values("time")
                w = (g.stage < thr[sid]) & (g.pmax >= thr[sid])
                rh.append(score_gauge_precise(pd.DatetimeIndex(g.time) + shift, w.values, s15[sid], thr[sid],
                                              *WINDOWS[name], step_min=60))
            out.append({"split": name, "delay_min": d, "model": "headline 15-min", **summarize_precise(r15)})
            out.append({"split": name, "delay_min": d, "model": "Round 1 hourly", **summarize_precise(rh)})
            print(out[-2], "\n", out[-1], flush=True)
    return out


def main():
    p, first, m = measure()
    print(json.dumps({k: v for k, v in m.items() if k != "per_gauge_median_age_min"}, indent=1))
    d50, d90 = m["data_age_min"]["median"], m["data_age_min"]["p90"]
    res = delayed([0, d50, d90])
    (OUTPUTS / "p11_latency.json").write_text(json.dumps(clean({"measured": m, "delayed_backtest": res,
                                                                "warning_f_headline": F}), indent=1, default=str, allow_nan=False))
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6))
    axes[0].hist(p.age_min.clip(upper=180), bins=36, color="#3182bd")
    for v, lab in ((d50, "median"), (d90, "90th percentile")):
        axes[0].axvline(v, color="#c92a2a", ls="--" if lab == "median" else ":", label=f"{lab}: {v:.0f} min")
    axes[0].set_xlabel("Age of the newest available reading at each poll (minutes, capped at 180)")
    axes[0].set_ylabel("Gauge-polls")
    axes[0].set_title(f"How old is live USGS data? {m['successful_polls']} polls over {m['hours_covered_by_polls']} h, "
                      f"{m['gauges']} gauges", fontsize=10)
    axes[0].legend()
    r = pd.DataFrame(res)
    for model, c in (("headline 15-min", "#e6550d"), ("Round 1 hourly", "#9ecae1")):
        q = r[(r.model == model) & (r.split == "test")].sort_values("delay_min")
        axes[1].plot(q.delay_min, q.hits, "-o", color=c, label=f"{model}: Aug 2022 onsets warned")
        q = r[(r.model == model) & (r.split == "validation")].sort_values("delay_min")
        axes[1].plot(q.delay_min, q.hits / q.onsets * 24, "--s", color=c, alpha=0.6,
                     label=f"{model}: 2024-25 share warned (scaled to 24)")
    axes[1].set_xlabel("Data delay applied in the backtest (minutes)")
    axes[1].set_ylabel("Onsets warned in advance")
    axes[1].set_title("Warnings lost to data delay", fontsize=10)
    axes[1].grid(alpha=0.3)
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p11_latency.png", dpi=140)
    print("Saved outputs/p11_latency.png")


if __name__ == "__main__":
    main()
