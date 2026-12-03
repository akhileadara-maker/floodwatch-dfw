"""Round 2, item 4 (part 1): warning rules and thresholds.

A. Official NWS flood stage vs our 99.5th-percentile threshold, for every DFW
   gauge that has an NWS flood stage.
B. A "consecutive hours" rule: only alert after the warning condition has held
   for N hours in a row (N = 1, 2, 3).
C. A misses-vs-false-alarms trade-off curve: make the warning more or less
   sensitive with a margin f, then plot misses against false alarms for the
   2024-25 validation years and for the Aug 2022 test storm.
      warn if predicted max >= threshold - f * (threshold - 7-day low)
   f = 0 is the Round 1 rule; f > 0 warns earlier (more sensitive); f < 0 later.

THE RULE: settings (N, f) are chosen on 2024-25 VALIDATION only, by the
highest CSI (critical success index, the score NWS uses for warnings):
      CSI = hits / (hits + misses + false alarms)
The Aug 2022 numbers for the chosen setting are then reported as they come out.

Run:  .venv/bin/python pipeline/p9_warning_rules.py
Outputs: outputs/p9_warning_rules.json, p9_tradeoff.png, p9_tradeoff.csv, p9_nws_vs_p995.csv
"""
import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import nws_stages
from config import BBOX, OUTPUTS, PROCESSED
from p5_backtest import predict_stages, score_gauge
from p6_export_app import clean

FS = np.round(np.arange(-0.5, 0.51, 0.05), 2) + 0.0   # sensitivity margins to sweep (+0.0 turns -0.0 into 0.0)
NS = [1, 2, 3]                                 # consecutive warning hours


def prepare(df, models):
    """GBM forecast of the max stage over the next 3 h, for every row."""
    df = df.dropna(subset=["stage"]).sort_values(["site_id", "time"]).copy()
    p = predict_stages(df, models, ["gbm"])["gbm"]
    df["pred_max"] = p.max(axis=1)
    df["base"] = df.stage - df.stage_above_7d_min
    return df


def score(df, thr, f=0.0, n=1):
    """Hits, misses, false alarms, leads over all gauges for one rule."""
    hits = misses = fa = 0
    leads, per = [], {}
    for sid, g in df.groupby("site_id"):
        if sid not in thr or pd.isna(thr[sid]):
            continue
        t = thr[sid]
        trigger = t - f * (t - g.base).clip(lower=0)
        raw = (g.stage < t) & (g.pred_max >= trigger)
        if n > 1:
            # Alert only once the warning has held for n consecutive hours.
            # Re-index to a full hourly clock so "consecutive" means real hours.
            full = pd.Series(raw.values, index=pd.DatetimeIndex(g.time))
            full = full.reindex(pd.date_range(full.index.min(), full.index.max(), freq="1h"), fill_value=False)
            held = full.astype(int).rolling(n).sum().eq(n)
            raw = pd.Series(held.reindex(pd.DatetimeIndex(g.time)).values, index=g.index)
        r = score_gauge(pd.DatetimeIndex(g.time), g.stage.values, raw.values, t)
        h = sum(1 for l in r["leads_h"] if l > 0)
        hits += h
        misses += r["n_missed"]
        fa += r["n_false_alarms"]
        leads += [l for l in r["leads_h"] if l > 0]
        per[sid] = {"onsets": r["n_onsets"], "hits": h, "false_alarms": r["n_false_alarms"]}
    csi = hits / (hits + misses + fa) if hits + misses + fa else None
    return {"hits": hits, "misses": misses, "false_alarms": fa, "onsets": hits + misses,
            "csi": None if csi is None else round(csi, 4),
            "median_lead_h": float(np.median(leads)) if leads else None,
            "mean_lead_h_when_warned": round(float(np.mean(leads)), 3) if leads else None,
            "per_gauge": per}


def main():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    models = joblib.load(PROCESSED / "models.joblib")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")
    gauges = pd.read_csv(PROCESSED / "gauges.csv").set_index("site_id")
    val = prepare(df[df.split == "val"], models)
    test = prepare(df[df.split == "test"], models)
    years = (val.time.max() - val.time.min()) / pd.Timedelta(days=365.25)
    p995 = thr.threshold_ft.dropna()
    out = {"validation_years": round(years, 2)}

    # ---- A. NWS flood stage vs 99.5th percentile -----------------------------
    nws = nws_stages.flood_stages(BBOX).set_index("site_id")
    fs = nws.flood_stage_ft.reindex(p995.index).fillna(gauges.nws_flood_stage_ft.reindex(p995.index)).dropna()
    src = pd.Series(np.where(nws.flood_stage_ft.reindex(fs.index).notna(), "NWS NWPS", "USGS metadata"), index=fs.index)
    comp = pd.DataFrame({"name": gauges.name.reindex(fs.index), "nws_flood_stage_ft": fs, "source": src,
                         "p995_threshold_ft": p995.reindex(fs.index),
                         "action_stage_ft": nws.action_ft.reindex(fs.index)})
    rowsA = []
    for label, th in (("99.5th percentile", p995.reindex(fs.index)), ("NWS flood stage", fs)):
        for split, d in (("validation", val), ("test", test)):
            s = score(d[d.site_id.isin(fs.index)], th)
            rowsA.append({"threshold": label, "split": split, **{k: v for k, v in s.items() if k != "per_gauge"}})
            for sid, pg in s["per_gauge"].items():
                comp.loc[sid, f"{label}|{split}|onsets"] = pg["onsets"]
                comp.loc[sid, f"{label}|{split}|hits"] = pg["hits"]
    comp.to_csv(OUTPUTS / "p9_nws_vs_p995.csv")
    out["nws_vs_p995"] = {"gauges_with_nws_flood_stage": int(len(fs)),
                          "sources": src.value_counts().to_dict(), "results": rowsA}
    print(f"A. {len(fs)} DFW gauges have an NWS flood stage ({src.value_counts().to_dict()})")
    print(pd.DataFrame(rowsA).to_string(index=False))

    # ---- B + C. consecutive hours and sensitivity sweep ----------------------
    rows = []
    for n in NS:
        for f in FS:
            for split, d in (("validation", val), ("test", test)):
                s = score(d, p995, f, n)
                rows.append({"n_consecutive": n, "f": f, "split": split,
                             **{k: v for k, v in s.items() if k != "per_gauge"}})
    sweep = pd.DataFrame(rows)
    sweep["false_alarms_per_gauge_year"] = np.where(sweep.split == "validation",
                                                    sweep.false_alarms / (p995.size * years), np.nan)
    sweep.to_csv(OUTPUTS / "p9_tradeoff.csv", index=False)
    v = sweep[sweep.split == "validation"]
    best = v.sort_values(["csi", "median_lead_h"], ascending=False).iloc[0]
    base_v = v[(v.n_consecutive == 1) & (v.f == 0)].iloc[0]
    tsw = sweep[sweep.split == "test"].set_index(["n_consecutive", "f"])
    chosen_test = tsw.loc[(best.n_consecutive, best.f)]
    base_test = tsw.loc[(1, 0.0)]
    out["consecutive_hours"] = sweep[(sweep.f == 0)].drop(columns="f").to_dict("records")
    out["chosen_on_validation"] = {"n_consecutive": int(best.n_consecutive), "f": float(best.f),
                                   "validation": best.drop(["split"]).to_dict(),
                                   "test": chosen_test.drop("split").to_dict()}
    out["round1_rule"] = {"validation": base_v.drop("split").to_dict(), "test": base_test.drop("split").to_dict()}
    out["new_headline_rule"] = bool(best.csi > base_v.csi and (best.n_consecutive, best.f) != (1, 0.0))
    print("\nB. Consecutive-hours rule (f = 0):")
    print(sweep[sweep.f == 0][["n_consecutive", "split", "hits", "misses", "false_alarms", "csi", "median_lead_h"]]
          .to_string(index=False))
    print(f"\nC. Best on validation: N={int(best.n_consecutive)}, f={best.f}: CSI {best.csi} "
          f"(Round 1 rule: {base_v.csi}). Test for that rule: hits {chosen_test.hits}, misses {chosen_test.misses}, "
          f"false alarms {chosen_test.false_alarms}, CSI {chosen_test.csi}")
    (OUTPUTS / "p9_warning_rules.json").write_text(json.dumps(clean(out), indent=1, default=str, allow_nan=False))

    # ---- Chart: misses vs false alarms ---------------------------------------
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))
    colors = {1: "#e6550d", 2: "#3182bd", 3: "#31a354"}
    for ax, split, title in zip(axes, ("validation", "test"),
                                ("2024-25 validation (settings chosen here)", "Aug 2022 test storm (not used to choose)")):
        s = sweep[sweep.split == split]
        for n in NS:
            q = s[s.n_consecutive == n].sort_values("f")
            ax.plot(q.false_alarms, q.misses, "-o", ms=3, color=colors[n], label=f"{n} consecutive warning hour(s)")
        r1 = s[(s.n_consecutive == 1) & (s.f == 0)].iloc[0]
        ch = s[(s.n_consecutive == best.n_consecutive) & (s.f == best.f)].iloc[0]
        ax.plot(r1.false_alarms, r1.misses, "s", ms=11, mfc="none", mec="black", mew=2, label="Round 1 rule (N=1, f=0)")
        ax.plot(ch.false_alarms, ch.misses, "*", ms=16, color="gold", mec="black",
                label=f"Best validation CSI (N={int(best.n_consecutive)}, f={best.f})")
        ax.set_xlabel("False alarms")
        ax.set_ylabel("Missed flood onsets")
        ax.set_title(title, fontsize=11)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=8)
    fig.suptitle("Trade-off: more sensitive warnings (to the right) catch more floods but cry wolf more", fontsize=12)
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p9_tradeoff.png", dpi=140)
    print("Saved outputs/p9_tradeoff.png")


if __name__ == "__main__":
    main()
