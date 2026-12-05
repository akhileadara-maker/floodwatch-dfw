"""Round 3, item 4: re-tune the warning sensitivity WITH the measured data delay.

Live USGS data is a median 41.1 minutes old when it arrives (outputs/p11_latency.json).
Round 2 chose the warning sensitivity f assuming no delay. Here every warning's issue
time is shifted by the measured median delay, f is swept on 2024-25 VALIDATION only,
the best f by CSI is chosen, and only then is the Aug 2022 storm scored at that f.

Warning rule (same as the headline): warn when the gauge is below its threshold and
the forecast max over the next 3 h >= threshold - f x (threshold - 7-day low).
Larger f = warn earlier / more often (more catches, more false alarms).

Run:  .venv/bin/python pipeline/p17_delay_tuning.py
Outputs: outputs/p17_delay_tuning.json / .csv / .png
"""
import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import OUTPUTS, PROCESSED
from features import FEATURES
from p12_experiments import WINDOWS, build_dataset15, split_rows
from p15_headline import F as F_HEADLINE, predict
from scoring15 import load_stage15, score_gauge_precise, summarize_precise

FS = [round(x, 2) for x in np.arange(-0.3, 0.81, 0.05)]
VAL_YEARS = 1.83   # same as p15_headline.json validation_years


def main():
    lat = json.loads((OUTPUTS / "p11_latency.json").read_text())["measured"]
    delay = lat["data_age_min"]["median"]
    shift = pd.Timedelta(minutes=delay)
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"].dropna()
    s15 = load_stage15(thr.index)

    # Precompute forecasts once per split and model
    m15 = joblib.load(PROCESSED / "models_15min.joblib")
    parts = split_rows(build_dataset15())
    hourly = pd.read_parquet(PROCESSED / "dataset.parquet")
    mh = joblib.load(PROCESSED / "models.joblib")
    pre = {}
    for split, hs in (("validation", "val"), ("test", "test")):
        r15 = predict(parts[split], m15)
        hr = hourly[hourly.split == hs].dropna(subset=["stage"]).reset_index(drop=True)
        hr = hr.assign(pmax=np.column_stack([hr.stage + mh[k]["gbm"].predict(hr[FEATURES]) for k in (1, 2, 3)]).max(axis=1),
                       base=hr.stage - hr.stage_above_7d_min)
        pre[("headline 15-min", split)] = (r15, 15)
        pre[("Round 1 hourly", split)] = (hr, 60)

    def run(model, split, f, per_gauge=False):
        rows, step = pre[(model, split)]
        res = []
        for sid, g in rows.groupby("site_id"):
            if sid not in thr or sid not in s15:
                continue
            g = g.sort_values("time")
            t = thr[sid]
            w = (g.stage < t) & (g.pmax >= t - f * (t - g.base).clip(lower=0))
            res.append(score_gauge_precise(pd.DatetimeIndex(g.time) + shift, w.values, s15[sid], t,
                                           *WINDOWS[split], step_min=step) | {"site_id": sid})
        if per_gauge:
            return res
        out = summarize_precise(res)
        if split == "validation":
            out["false_alarms_per_gauge_year"] = round(out["false_alarms"] / (len(res) * VAL_YEARS), 2)
        return out

    sweep, chosen = [], {}
    for model in ("headline 15-min", "Round 1 hourly"):
        for f in FS:
            r = run(model, "validation", f)
            sweep.append({"model": model, "f": f, **r})
            print(model, f, r, flush=True)
        v = [s for s in sweep if s["model"] == model]
        best = max(v, key=lambda s: (s["csi"] or 0))
        test = run(model, "test", best["f"])
        test_no_retune = run(model, "test", F_HEADLINE if model == "headline 15-min" else 0.0)
        chosen[model] = {"f_chosen_on_validation_with_delay": best["f"], "validation": best,
                         "test_aug_2022": test,
                         "test_aug_2022_with_delay_but_old_f": test_no_retune,
                         "old_f": F_HEADLINE if model == "headline 15-min" else 0.0}
        print(model, json.dumps(chosen[model], indent=1), flush=True)

    # Is the validation difference between the two tuned models real? Bootstrap over
    # gauges (validation only): resample the gauges with replacement, recompute both CSIs.
    pg = {m: {r["site_id"]: r for r in run(m, "validation", chosen[m]["f_chosen_on_validation_with_delay"], True)}
          for m in chosen}
    sids = sorted(set(pg["headline 15-min"]) & set(pg["Round 1 hourly"]))

    def counts(m, ids):
        h = sum(sum(1 for l in pg[m][s]["leads_min"] if l > 0) for s in ids)
        n = sum(len(pg[m][s]["leads_min"]) for s in ids)
        fa = sum(pg[m][s]["n_false_alarms"] for s in ids)
        return h / (n + fa) if n + fa else np.nan      # CSI = h / (h + misses + fa)

    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(2000):
        ids = rng.choice(sids, size=len(sids), replace=True)
        diffs.append(counts("Round 1 hourly", ids) - counts("headline 15-min", ids))
    diffs = np.array(diffs)
    boot = {"gauges": len(sids), "resamples": 2000,
            "csi_hourly_minus_headline_point": round(counts("Round 1 hourly", sids) - counts("headline 15-min", sids), 4),
            "ci95": [round(float(np.nanpercentile(diffs, 2.5)), 4), round(float(np.nanpercentile(diffs, 97.5)), 4)],
            "share_of_resamples_hourly_ahead": round(float(np.nanmean(diffs > 0)), 3)}
    print("bootstrap", boot, flush=True)

    tab = pd.DataFrame(sweep)
    tab.to_csv(OUTPUTS / "p17_delay_tuning.csv", index=False)
    (OUTPUTS / "p17_delay_tuning.json").write_text(json.dumps({
        "delay_min": delay, "delay_source": "median data age, outputs/p11_latency.json",
        "rule": "f chosen by validation CSI with the delay applied; Aug 2022 scored only at the chosen f",
        "chosen": chosen, "validation_bootstrap_tuned_models": boot, "sweep": sweep}, indent=1, default=str))

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
    for model, c in (("headline 15-min", "#e6550d"), ("Round 1 hourly", "#3182bd")):
        q = tab[tab.model == model]
        axes[0].plot(q.false_alarms, q.misses, "-o", color=c, ms=3, label=model)
        b = chosen[model]["validation"]
        axes[0].plot(b["false_alarms"], b["misses"], "*", color=c, ms=16, mec="black",
                     label=f"{model}: chosen f={chosen[model]['f_chosen_on_validation_with_delay']:g}")
        axes[1].plot(q.f, q.csi, "-o", color=c, ms=3, label=model)
    axes[0].set_xlabel("False alarms, 2024-25 validation")
    axes[0].set_ylabel("Missed onsets (of 321)")
    axes[0].set_title(f"Misses vs false alarms with a {delay:.0f}-min data delay", fontsize=10)
    axes[1].set_xlabel("Warning sensitivity f (higher = warn earlier)")
    axes[1].set_ylabel("Validation CSI")
    axes[1].set_title("Choosing f on validation, delay applied", fontsize=10)
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p17_delay_tuning.png", dpi=140)


if __name__ == "__main__":
    main()
