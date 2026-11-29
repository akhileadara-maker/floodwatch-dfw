"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { Crossing, Gauge, LiveGauge, Replay, RiskState, STATE_COLORS, STATE_LABELS } from "@/lib/types";

const MapView = dynamic(() => import("./MapView"), { ssr: false, loading: () => <div className="map" /> });

type Mode = "live" | "replay";
interface Alert { id: string; event: string; headline: string; severity: string; ends: string }

const fmtLocal = (iso: string) =>
  new Date(iso).toLocaleString("en-US", {
    timeZone: "America/Chicago", weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });

export default function FloodApp() {
  const [mode, setMode] = useState<Mode>("replay");
  const [gauges, setGauges] = useState<Gauge[]>([]);
  const [crossings, setCrossings] = useState<Crossing[]>([]);
  const [replay, setReplay] = useState<Replay | null>(null);
  const [live, setLive] = useState<{ generated_at: string | null; gauges: LiveGauge[]; source: string } | null>(null);
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [trustedOnly, setTrustedOnly] = useState(false);
  const [watched, setWatched] = useState<Set<string>>(new Set());
  const [contact, setContact] = useState("");
  const [signupMsg, setSignupMsg] = useState<string | null>(null);

  // Static data from the pipeline (app/public/data/*.json)
  useEffect(() => {
    Promise.all([
      fetch("/data/gauges.json").then((r) => r.json()),
      fetch("/data/crossings.json").then((r) => r.json()),
      fetch("/data/replay.json").then((r) => r.json()),
    ]).then(([g, c, rp]) => {
      setGauges(g);
      setCrossings(c);
      setReplay(rp);
      // Start the replay just before the first warnings appear
      const first = (rp as Replay).frames.findIndex((f) => Object.values(f.g).some((v) => v[0] >= 2));
      setFrame(Math.max(0, first - 3));
    });
    fetch("/api/live").then((r) => r.json()).then(setLive);
    fetch("/api/alerts").then((r) => r.json()).then((d) => setAlerts(d.alerts ?? []));
  }, []);

  // Replay animation: one hour per 700 ms
  useEffect(() => {
    if (!playing || !replay) return;
    const id = setInterval(() => {
      setFrame((f) => {
        if (f >= replay.frames.length - 1) {
          setPlaying(false);
          return f;
        }
        return f + 1;
      });
    }, 700);
    return () => clearInterval(id);
  }, [playing, replay]);

  const gaugeById = useMemo(() => new Map(gauges.map((g) => [g.id, g])), [gauges]);
  const liveById = useMemo(() => new Map((live?.gauges ?? []).map((g) => [g.site_id, g])), [live]);
  const current = replay?.frames[frame];

  const stateOf = useCallback(
    (gid: string | null): number | null => {
      if (!gid) return null;
      if (mode === "replay") return current?.g[gid]?.[0] ?? null;
      return liveById.get(gid)?.state ?? null;
    },
    [mode, current, liveById],
  );

  const gaugeInfo = useCallback(
    (gid: string) => {
      const g = gaugeById.get(gid);
      if (!g) return gid;
      let now = "";
      if (mode === "replay" && current?.g[gid]) {
        const [, st, pr] = current.g[gid];
        now = st !== null ? `<br>Level ${st.toFixed(1)} ft, predicted max next 3 h ${pr?.toFixed(1)} ft` : "";
      } else if (mode === "live" && liveById.get(gid)) {
        const l = liveById.get(gid)!;
        now = `<br>Level ${l.stage_ft.toFixed(1)} ft, +1h ${l.pred_1h_ft.toFixed(1)}, +2h ${l.pred_2h_ft.toFixed(1)}, +3h ${l.pred_3h_ft.toFixed(1)} ft`;
      }
      return `${g.name}${g.threshold_ft !== null ? `<br>High-water threshold ${g.threshold_ft.toFixed(1)} ft` : ""}${now}`;
    },
    [gaugeById, mode, current, liveById],
  );

  const shown = useMemo(
    () => crossings.filter((c) => !trustedOnly || c.match_quality !== "weak"),
    [crossings, trustedOnly],
  );
  const counts = useMemo(() => {
    const n = [0, 0, 0, 0, 0];
    for (const c of shown) {
      const s = stateOf(c.gauge_id);
      n[s === null ? 4 : s]++;
    }
    return n;
  }, [shown, stateOf]);

  const toggleWatch = useCallback((id: string) => {
    setWatched((w) => {
      const n = new Set(w);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }, []);

  async function signup(e: React.FormEvent) {
    e.preventDefault();
    setSignupMsg(null);
    const res = await fetch("/api/signup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contact, crossing_ids: [...watched] }),
    });
    const d = await res.json();
    setSignupMsg(d.ok ? `Signed up for ${watched.size} crossing(s). Saved to ${d.stored}. (Texts are a demo stub.)` : d.error);
  }

  const rain = mode === "replay" && replay && current ? { grid: replay.grid, values: current.rain } : null;

  return (
    <div className="shell">
      <aside className="panel">
        <header>
          <h1>FloodWatch DFW</h1>
          <p className="sub">Predicts which low-water crossings will flood in the next 1 to 3 hours.</p>
        </header>

        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === "replay"} onClick={() => setMode("replay")}>Replay: Aug 2022 flood</button>
          <button role="tab" aria-selected={mode === "live"} onClick={() => { setMode("live"); setPlaying(false); }}>Live</button>
        </div>

        {mode === "replay" && replay && current && (
          <section>
            <div className="clock">{fmtLocal(current.t)} CDT</div>
            <div className="controls">
              <button onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Play"}</button>
              <input
                type="range" min={0} max={replay.frames.length - 1} value={frame}
                onChange={(e) => { setFrame(+e.target.value); setPlaying(false); }}
                aria-label="Replay time"
              />
            </div>
            <p className="note">
              Every hour, the model sees only data available at that moment. Blue = rain in the past hour (NOAA MRMS radar).
            </p>
          </section>
        )}

        {mode === "live" && (
          <section>
            {live && live.gauges.length > 0 ? (
              <div className="clock">Model run {fmtLocal(live.generated_at!)} CDT <span className="muted">({live.source})</span></div>
            ) : (
              <p className="note">No live predictions yet. Run <code>pipeline/p7_live.py</code> to create them.</p>
            )}
            <h2>National Weather Service alerts</h2>
            {alerts === null ? (
              <p className="muted">Loading…</p>
            ) : alerts.length === 0 ? (
              <p className="muted">No active alerts for DFW counties.</p>
            ) : (
              <ul className="alerts">
                {alerts.map((a) => (
                  <li key={a.id}><b>{a.event}</b><br /><span className="muted">{a.headline}</span></li>
                ))}
              </ul>
            )}
          </section>
        )}

        <section>
          <h2>Crossings ({shown.length})</h2>
          <ul className="legend">
            {STATE_LABELS.map((l, i) => (
              <li key={l}><span className="dot" style={{ background: STATE_COLORS[i] }} />{l}<b>{counts[i]}</b></li>
            ))}
            <li><span className="dot" style={{ background: "#9aa0a6" }} />No gauge data<b>{counts[4]}</b></li>
          </ul>
          <label className="check">
            <input type="checkbox" checked={trustedOnly} onChange={(e) => setTrustedOnly(e.target.checked)} />
            Hide crossings with only a weak gauge match
          </label>
        </section>

        <section>
          <h2>Get alerts</h2>
          <p className="note">Click crossings on the map and choose “Watch this crossing”. Watching: {watched.size}</p>
          <form onSubmit={signup} className="signup">
            <input value={contact} onChange={(e) => setContact(e.target.value)} placeholder="Phone (10 digits) or email" aria-label="Phone or email" />
            <button type="submit" disabled={watched.size === 0 || !contact}>Sign up</button>
          </form>
          {signupMsg && <p className="note">{signupMsg}</p>}
        </section>

        <footer className="muted">
          Data: USGS Water Data API, NOAA MRMS, TxGIO low-water crossing inventory, NWS. Student project, not an official warning system.
          Turn around, don’t drown.
        </footer>
      </aside>

      <MapView
        crossings={shown}
        gauges={gauges}
        stateOf={stateOf as (g: string | null) => RiskState | null}
        gaugeInfo={gaugeInfo}
        rain={rain}
        watched={watched}
        onToggleWatch={toggleWatch}
      />
    </div>
  );
}
