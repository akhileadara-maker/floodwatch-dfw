"""Minute-precise warning scoring (Round 2).

Round 1 scored everything on an HOURLY clock: an onset "at 14:00" meant the
water crossed sometime between 13:00 and 14:00, so a "1-hour lead" really meant
somewhere between 0 and 1 hour. Here:
  * flood onsets come from the raw 15-minute readings (the first reading at or
    above the threshold after 6+ hours below it), and
  * every warning has an ISSUE TIME: when the forecast could actually be made.
    With a data delay of d minutes, a forecast that uses the reading at time t
    can't be issued before t + d (item 5).
Lead time = onset time - issue time of the first warning in the run that covered
the onset (capped at the 3 h forecast horizon), in minutes.
A miss = no warning issued in the 3 hours before the onset.
A false alarm = a run of consecutive warnings where no reading reached the
threshold within 3 hours after any of them.
"""
import numpy as np
import pandas as pd

ONSET_GAP_H = 6


def onsets15(s15, thr, start, end):
    """First 15-min readings at/above thr after >= 6 h with no reading above it."""
    s = s15.dropna()
    above = s[s >= thr]
    if above.empty:
        return []
    t = above.index
    gaps = np.diff(t.values) > np.timedelta64(ONSET_GAP_H, "h")
    first = np.concatenate([[True], gaps])
    out = [x for x in t[first] if start <= x < end]
    return out


def score_gauge_precise(issue, warn, s15, thr, start, end, horizon_h=3, step_min=60):
    """issue: DatetimeIndex of forecast issue times (already including any delay)
    warn: bool array, same length. step_min: spacing between issues (60 or 15),
    used to decide which warnings are "consecutive"."""
    issue = pd.DatetimeIndex(issue)
    warn = np.asarray(warn, bool)
    H = pd.Timedelta(hours=horizon_h)
    ons = onsets15(s15, thr, start, end)
    wt = issue[warn]
    # Warning runs: consecutive issues (no gap bigger than one step)
    runs = []
    if len(wt):
        brk = np.diff(wt.values) > np.timedelta64(int(step_min * 1.5), "m")
        idx = np.concatenate([[0], np.where(brk)[0] + 1, [len(wt)]])
        runs = [wt[idx[i]:idx[i + 1]] for i in range(len(idx) - 1)]
    run_start = {}
    for r in runs:
        for x in r:
            run_start[x] = r[0]
    leads = []
    for T in ons:
        w = wt[(wt >= T - H) & (wt < T)]
        if len(w) == 0:
            leads.append(0.0)
            continue
        first = run_start[w[-1]]
        leads.append(min((T - first) / pd.Timedelta(minutes=1), horizon_h * 60.0))
    # False alarms (only runs that start inside the scoring window)
    above_t = s15[s15 >= thr].dropna().index
    fa = 0
    for r in runs:
        if not (start <= r[0] < end):
            continue
        ok = False
        for x in r:
            j = above_t.searchsorted(x, side="right")
            if j < len(above_t) and above_t[j] <= x + H:
                ok = True
                break
        fa += 0 if ok else 1
    return {"onsets": [str(x) for x in ons], "leads_min": leads, "n_onsets": len(ons),
            "n_missed": sum(1 for l in leads if l <= 0), "n_false_alarms": fa}


def summarize_precise(results):
    """results: list of per-gauge dicts from score_gauge_precise."""
    leads = [l for r in results for l in r["leads_min"]]
    hits = [l for l in leads if l > 0]
    fa = sum(r["n_false_alarms"] for r in results)
    h, m = len(hits), len(leads) - len(hits)
    return {"onsets": len(leads), "hits": h, "misses": m, "false_alarms": fa,
            "csi": round(h / (h + m + fa), 4) if h + m + fa else None,
            "median_lead_min": float(np.median(hits)) if hits else None,
            "mean_lead_min_when_warned": round(float(np.mean(hits)), 1) if hits else None}


def load_stage15(site_ids):
    from config import PROCESSED
    out = {}
    for sid in site_ids:
        p = PROCESSED / "stage15" / f"{sid}.parquet"
        if p.exists():
            out[sid] = pd.read_parquet(p)[sid]
    return out
