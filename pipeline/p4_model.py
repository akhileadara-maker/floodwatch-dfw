"""Phase 4: train and compare models that predict gage height 1, 2, 3 hours ahead.

Models (all predict the CHANGE in water level over the next k hours):
  1. Persistence  - "the water level won't change". Zero learning. Any model
                    that can't beat this is useless.
  2. Linear       - ridge regression: a weighted sum of the features.
  3. Gradient boosting - hundreds of small decision trees, each one fixing
                    the previous trees' mistakes.

Run:  .venv/bin/python pipeline/p4_model.py
Outputs:
  data/processed/models.joblib        trained models
  outputs/p4_metrics.json             every number in the comparison table
  outputs/p4_model_comparison.md      the comparison table (copied into REVIEW.md)
  outputs/p4_model_comparison.png     chart
  outputs/p4_feature_importance.png   which features the boosted model relies on
"""
import json
import time

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from config import HORIZONS, OUTPUTS, PROCESSED
from features import FEATURES


def make_linear():
    # Imputer: fills the few missing values (e.g. unknown drainage area) with the median.
    # Scaler: puts every feature on the same scale so the penalty treats them fairly.
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=1.0))


def make_gbm():
    return HistGradientBoostingRegressor(
        max_iter=400,          # number of trees
        learning_rate=0.08,    # how much each tree is allowed to correct
        max_leaf_nodes=31,     # how detailed each tree can be
        l2_regularization=1.0,
        early_stopping=False,  # fixed size: no random validation split inside time series
        random_state=0)


def rmse(a, b):
    return float(np.sqrt(np.mean((np.asarray(a) - np.asarray(b)) ** 2)))


def evaluate(df, preds, k, thr):
    """RMSE of the predicted future stage on (a) all hours and (b) high-water
    hours, i.e. hours where the real future stage was at/above the gauge's
    high-water threshold. (b) is the part that matters for flood warnings."""
    y = df[f"target_{k}h"].values
    future_stage = df["stage"].values + y
    high = future_stage >= df["site_id"].map(thr).values
    out = {"n_all": int(len(y)), "n_high": int(high.sum())}
    for name, p in preds.items():
        out[f"{name}_rmse_all"] = rmse(p, y)
        out[f"{name}_rmse_high"] = rmse(p[high], y[high]) if high.any() else None
    return out


def main():
    df = pd.read_parquet(PROCESSED / "dataset.parquet")
    thr = pd.read_csv(PROCESSED / "thresholds.csv").set_index("site_id")["threshold_ft"]
    # STRICT CHECK (Round 2 fix): its own dataset whose cleaning statistics and
    # thresholds come only from data before Aug 10, 2022 (see p3_build_dataset.py).
    ds = pd.read_parquet(PROCESSED / "dataset_strict.parquet")
    thr_s = pd.read_csv(PROCESSED / "thresholds_strict.csv").set_index("site_id")["threshold_ft"].dropna()
    ds = ds[ds.site_id.isin(thr_s.index)]          # only gauges that have a strict threshold
    models, metrics = {}, {}

    for k in HORIZONS:
        tgt = f"target_{k}h"
        d = df.dropna(subset=[tgt, "stage"])
        train = d[d.split == "train"]
        dss = ds.dropna(subset=[tgt, "stage"])
        strict = dss[dss.strict_train & (dss.split == "train")]
        print(f"\n=== {k}-hour horizon: {len(train):,} training rows ===")

        t0 = time.time()
        lin = make_linear().fit(train[FEATURES], train[tgt])
        gbm = make_gbm().fit(train[FEATURES], train[tgt])
        # Stricter check: a boosted model trained ONLY on data from before Aug 2022
        gbm_strict = make_gbm().fit(strict[FEATURES], strict[tgt])
        print(f"  trained in {time.time() - t0:.0f}s")
        models[k] = {"linear": lin, "gbm": gbm, "gbm_strict": gbm_strict}

        for split in ("val", "test"):
            s = d[d.split == split]
            preds = {"persistence": np.zeros(len(s)),
                     "linear": lin.predict(s[FEATURES]),
                     "gbm": gbm.predict(s[FEATURES])}
            m = evaluate(s, preds, k, thr)
            metrics[f"{split}_{k}h"] = m
            print(f"  {split}: " + ", ".join(f"{n}={m[f'{n}_rmse_high']:.3f}" for n in preds
                                             if m[f"{n}_rmse_high"] is not None)
                  + f"  (RMSE ft on {m['n_high']} high-water hours)")
            # Strict check, on the strict dataset with strict thresholds
            ss = dss[dss.split == split]
            ms = evaluate(ss, {"persistence": np.zeros(len(ss)), "gbm_strict": gbm_strict.predict(ss[FEATURES])}, k, thr_s)
            metrics[f"strict_{split}_{k}h"] = ms
            print(f"  strict {split}: persistence={ms['persistence_rmse_high']:.3f}, "
                  f"gbm_strict={ms['gbm_strict_rmse_high']:.3f} ({ms['n_high']} high-water hours)")

    joblib.dump(models, PROCESSED / "models.joblib")
    (OUTPUTS / "p4_metrics.json").write_text(json.dumps(metrics, indent=1))

    # ---- Comparison table ----------------------------------------------------
    names = {"persistence": "Persistence (no change)", "linear": "Linear (ridge)",
             "gbm": "Gradient boosting"}
    lines = ["Error = RMSE of predicted water level, in feet (lower is better).",
             "\"High water\" = hours when the real level was at/above the gauge's high-water threshold.", "",
             "| Model | Split | " + " | ".join(f"{k}h all | {k}h high water" for k in HORIZONS) + " |",
             "|---|---|" + "---|---|" * len(HORIZONS)]
    for split, label in (("val", "Validation 2024-25"), ("test", "Test: Aug 2022 event")):
        for n, nice in names.items():
            cells = []
            for k in HORIZONS:
                m = metrics[f"{split}_{k}h"]
                hi = m[f"{n}_rmse_high"]
                cells += [f"{m[f'{n}_rmse_all']:.3f}", f"{hi:.3f}" if hi is not None else "n/a"]
            lines.append(f"| {nice} | {label} | " + " | ".join(cells) + " |")
    lines += ["", "STRICT CHECK: model, cleaning statistics and thresholds all from data before Aug 10, 2022",
              "(its own dataset and thresholds, so compare it with persistence on the same rows):", "",
              "| Model | Split | " + " | ".join(f"{k}h all | {k}h high water" for k in HORIZONS) + " |",
              "|---|---|" + "---|---|" * len(HORIZONS)]
    for split, label in (("val", "Validation 2024-25"), ("test", "Test: Aug 2022 event")):
        for n, nice in (("persistence", "Persistence (no change)"), ("gbm_strict", "Gradient boosting, strict")):
            cells = []
            for k in HORIZONS:
                m = metrics[f"strict_{split}_{k}h"]
                hi = m[f"{n}_rmse_high"]
                cells += [f"{m[f'{n}_rmse_all']:.3f}", f"{hi:.3f}" if hi is not None else "n/a"]
            lines.append(f"| {nice} | {label} | " + " | ".join(cells) + " |")
    lines.append("")
    for split in ("val", "test"):
        lines.append(f"{split}: rows per horizon = {metrics[f'{split}_1h']['n_all']:,}, "
                     f"high-water rows (1h) = {metrics[f'{split}_1h']['n_high']:,}")
    (OUTPUTS / "p4_model_comparison.md").write_text("\n".join(lines))
    print("\n".join(lines))

    # ---- Chart ---------------------------------------------------------------
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=False)
    for ax, split, title in zip(axes, ("val", "test"), ("Validation (2024-25)", "Test (Aug 2022 event)")):
        x = np.arange(len(HORIZONS))
        for i, n in enumerate(["persistence", "linear", "gbm"]):
            vals = [metrics[f"{split}_{k}h"][f"{n}_rmse_high"] or 0 for k in HORIZONS]
            ax.bar(x + (i - 1) * 0.27, vals, 0.27, label=names[n])
        ax.set_xticks(x, [f"{k} h ahead" for k in HORIZONS])
        ax.set_title(f"{title}: error during high water")
        ax.set_ylabel("RMSE (ft)")
        ax.grid(axis="y", alpha=0.3)
    axes[0].legend()
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p4_model_comparison.png", dpi=150)

    # ---- Feature importance (permutation): how much worse does the model get
    # if we scramble one feature? Bigger = model relies on it more.
    val = df[(df.split == "val")].dropna(subset=["target_1h"])
    # Use high-change hours plus a random sample of calm hours, so the result
    # reflects flood behaviour, not millions of calm hours.
    busy = val[val["target_1h"].abs() >= 0.5]
    calm = val.drop(busy.index).sample(min(20000, len(val) - len(busy)), random_state=0)
    sample = pd.concat([busy, calm])
    pi = permutation_importance(models[1]["gbm"], sample[FEATURES], sample["target_1h"],
                                n_repeats=3, random_state=0, scoring="neg_root_mean_squared_error")
    imp = pd.Series(pi.importances_mean, index=FEATURES).sort_values()
    imp.to_csv(OUTPUTS / "p4_feature_importance.csv")
    fig, ax = plt.subplots(figsize=(8, 6))
    imp.plot.barh(ax=ax, color="#3182bd")
    ax.set_xlabel("Increase in RMSE (ft) when this feature is scrambled")
    ax.set_title("What the 1-hour gradient boosting model relies on")
    fig.tight_layout()
    fig.savefig(OUTPUTS / "p4_feature_importance.png", dpi=150)
    print("\nFeature importance (1h GBM):\n" + imp.sort_values(ascending=False).round(4).to_string())


if __name__ == "__main__":
    main()
