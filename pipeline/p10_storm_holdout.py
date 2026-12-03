"""Round 2, item 4 (part 2): leave-one-storm-out.

The Aug 2022 storm is one storm. To see whether the result holds up on others,
we pick the biggest distinct storms in the 10 years of history (by average
24-hour rain across the airport gauges), and for EACH storm:
  1. Remove the 31 days centered on it (like the Aug 2022 holdout) from training.
     The Aug 2022 holdout month is always removed too.
  2. Train the models on everything else (2015 - Oct 2025).
  3. Recompute the high-water thresholds without that storm's month.
  4. Replay the storm hour by hour (2 days before to 4 days after its peak day)
     and score warnings exactly like Aug 2022.

Run:  .venv/bin/python pipeline/p10_storm_holdout.py
Outputs: outputs/p10_storm_holdout.json, p10_storm_holdout.csv, p10_storm_holdout.png
"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import HOLDOUT_END, HOLDOUT_START, HORIZONS, OUTPUTS, PROCESSED
from features import FEATURES
from p3_build_dataset import MIN_THRESHOLD_HOURS, THRESHOLD_PCTL
from p4_model import make_gbm, make_linear
from p5_backtest import run_period, summarize
from p6_export_app import clean

N_STORMS = 6
EXCLUDE_DAYS = 15     # +-15 days around the storm's peak day are removed from training
SCORE_BEFORE, SCORE_AFTER = 2, 4   # days scored around the peak day


def pick_storms():
    rain = pd.read_parquet(PROCESSED / "rain_hourly.parquet").where(lambda r: r <= 4.0)
    qc = pd.read_csv(OUTPUTS / "p3_rain_station_qc.csv", index_col=0)
    rain = rain[qc.index[qc.kept]]
    # Daily totals on the LOCAL calendar day, averaged over stations
    local = rain.copy()
    local.index = local.index.tz_convert("America/Chicago")
    daily = local.resample("1D").sum(min_count=1).mean(axis=1).dropna().sort_values(ascending=False)
    hold = (pd.Timestamp(HOLDOUT_START).tz_convert("America/Chicago"), pd.Timestamp(HOLDOUT_END).tz_convert("America/Chicago"))
    picks = []
    for day, amt in daily.items():
        if hold[0] - pd.Timedelta(days=EXCLUDE_DAYS) <= day <= hold[1] + pd.Timedelta(days=EXCLUDE_DAYS):
            continue   # that's the Aug 2022 test storm
        if any(abs((day - p).days) <= 7 for p, _ in picks):
            continue   # same storm as one already picked
        picks.append((day, amt))
        if len(picks) == N_STORMS:
            break
    return picks


def main():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    gauges = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    hold = (df.time >= pd.Timestamp(HOLDOUT_START)) & (df.time < pd.Timestamp(HOLDOUT_END))
    storms = pick_storms()
    print("Storms (local day, mean airport rain in):", [(f"{d:%Y-%m-%d}", round(a, 2)) for d, a in storms])
    rows, details = [], []
    for day, amt in storms:
        d0 = pd.Timestamp(day.strftime("%Y-%m-%d"), tz="America/Chicago").tz_convert("UTC")
        excl = (df.time >= d0 - pd.Timedelta(days=EXCLUDE_DAYS)) & (df.time < d0 + pd.Timedelta(days=EXCLUDE_DAYS + 1))
        pool = df[~excl & ~hold]
        tr = pool[pool.split.isin(["train", "val"])]
        # thresholds without this storm's month
        thr = tr.groupby("site_id").stage.quantile(THRESHOLD_PCTL / 100)
        n = tr.groupby("site_id").stage.count()
        thr = thr[n >= MIN_THRESHOLD_HOURS].round(2)
        models = {}
        for k in HORIZONS:
            t = tr.dropna(subset=[f"target_{k}h", "stage"])
            models[k] = {"linear": make_linear().fit(t[FEATURES], t[f"target_{k}h"]),
                         "gbm": make_gbm().fit(t[FEATURES], t[f"target_{k}h"])}
        win = df[(df.time >= d0 - pd.Timedelta(days=SCORE_BEFORE)) & (df.time < d0 + pd.Timedelta(days=SCORE_AFTER + 1))]
        win = win.dropna(subset=["stage"]).copy()
        res, _ = run_period(win, models, thr)
        s = summarize(res)
        for r in s.to_dict("records"):
            rows.append({"storm": f"{day:%Y-%m-%d}", "mean_airport_rain_in": round(amt, 2), **r})
        g = res[res.model == "gbm"]
        details.append({"storm": f"{day:%Y-%m-%d}", "gbm_per_gauge": [
            {"site_id": x.site_id, "name": gauges.name.get(x.site_id), "onsets": x.onsets, "leads_h": x.leads_h,
             "false_alarms": int(x.n_false_alarms)} for x in g.itertuples() if x.n_onsets or x.n_false_alarms]})
        print(f"\n== Storm {day:%Y-%m-%d} ({amt:.2f} in): trained on {len(tr):,} rows\n" + s.to_string(index=False))
    tab = pd.DataFrame(rows)
    tab["csi"] = tab.warned_in_advance / (tab.flood_onsets + tab.false_alarms).replace(0, np.nan)
    tab.to_csv(OUTPUTS / "p10_storm_holdout.csv", index=False)
    tot = tab.groupby("model")[["flood_onsets", "warned_in_advance", "missed", "false_alarms"]].sum()
    tot["csi"] = (tot.warned_in_advance / (tot.flood_onsets + tot.false_alarms)).round(4)
    print("\nALL STORMS TOGETHER:\n" + tot.to_string())
    (OUTPUTS / "p10_storm_holdout.json").write_text(json.dumps(clean(
        {"storms": [{"day": f"{d:%Y-%m-%d}", "mean_airport_rain_in": round(a, 2)} for d, a in storms],
         "exclude_days_each_side": EXCLUDE_DAYS, "scored_days": [-SCORE_BEFORE, SCORE_AFTER],
         "per_storm": tab.to_dict("records"), "totals": tot.reset_index().to_dict("records"),
         "details": details}), indent=1, default=str, allow_nan=False))

    # Chart: caught / missed / false alarms per storm, gradient boosting vs linear
    fig, ax = plt.subplots(figsize=(11, 4.8))
    st = tab.storm.unique()
    x = np.arange(len(st))
    for i, (m, c) in enumerate((("Gradient boosting", "#e6550d"), ("Linear", "#9ecae1"))):
        q = tab[tab.model == m].set_index("storm").reindex(st)
        ax.bar(x + (i - 0.5) * 0.38, q.warned_in_advance, 0.38, color=c, label=f"{m}: warned")
        ax.bar(x + (i - 0.5) * 0.38, q.missed, 0.38, bottom=q.warned_in_advance, color=c, alpha=0.35,
               hatch="//", label=f"{m}: missed")
        for xi, fa in zip(x + (i - 0.5) * 0.38, q.false_alarms):
            ax.text(xi, 0.3, f"FA {fa}", ha="center", fontsize=7, rotation=90, color="black")
    ax.set_xticks(x, [f"{s}\n({tab[tab.storm == s].mean_airport_rain_in.iloc[0]} in)" for s in st])
    ax.set_ylabel("Flood onsets (threshold crossings)")
    ax.set_title("Leave-one-storm-out: each storm replayed by a model that never saw it (FA = false alarms)")
    ax.legend(fontsize=8, ncol=2)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p10_storm_holdout.png", dpi=140)
    print("Saved outputs/p10_storm_holdout.png")


if __name__ == "__main__":
    main()
