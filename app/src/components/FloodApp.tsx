"use client";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import { Crossing, Gauge, LiveGauge, NO_DATA_COLOR, NO_DATA_STROKE, Replay, RiskState, STATE_COLORS } from "@/lib/types";
import { DICTS, Lang } from "@/lib/i18n";
import { displayState, isStale } from "@/lib/risk";
import { forecastSvg } from "@/lib/forecastSvg";

const MapView = dynamic(() => import("./MapView"), { ssr: false, loading: () => <div className="map" /> });

type Mode = "live" | "replay";
interface Alert { id: string; event: string; headline: string; severity: string; ends: string }
type Pick = "start" | "end" | null;

// Language lives in localStorage (remembered in this browser). A tiny external
// store lets React read it without a server/browser mismatch: the server
// always renders English, the browser then switches if needed.
const langListeners = new Set<() => void>();
const subscribeLang = (cb: () => void) => {
  langListeners.add(cb);
  return () => { langListeners.delete(cb); };
};
const readLang = (): Lang => {
  const fromUrl = new URLSearchParams(window.location.search).get("lang");   // shareable ?lang=es links
  if (fromUrl === "es" || fromUrl === "en") return fromUrl;
  const saved = window.localStorage.getItem("fw-lang");
  return saved === "es" || saved === "en" ? saved : navigator.language.startsWith("es") ? "es" : "en";
};
const writeLang = (l: Lang) => {
  window.localStorage.setItem("fw-lang", l);
  const u = new URL(window.location.href);
  if (u.searchParams.has("lang")) {
    u.searchParams.set("lang", l);
    window.history.replaceState(null, "", u);
  }
  langListeners.forEach((f) => f());
};
interface RouteResult {
  ok: boolean; error?: string; line?: [number, number][]; miles?: number; minutes?: number;
  flaggedOnFirstRoute?: number; stillPassesFlagged?: string[]; otherCrossingsOnRoute?: number;
}

const fmtLocal = (iso: string, lang: Lang) =>
  new Date(iso).toLocaleString(lang === "en" ? "en-US" : "es-US", {
    timeZone: "America/Chicago", weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });

// Text from data files goes into popup HTML, so escape it.
const esc = (s: string | null | undefined) =>
  (s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!);

export default function FloodApp() {
  const lang = useSyncExternalStore(subscribeLang, readLang, () => "en" as Lang);
  const setLang = writeLang;
  const t = DICTS[lang];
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
  const [now, setNow] = useState(0);   // set after load (Date.now() is not allowed during prerender)
  const [honeypot, setHoneypot] = useState("");
  const [pick, setPick] = useState<Pick>(null);
  const [routeStart, setRouteStart] = useState<[number, number] | null>(null);
  const [routeEnd, setRouteEnd] = useState<[number, number] | null>(null);
  const [routeRes, setRouteRes] = useState<RouteResult | null>(null);
  const [routing, setRouting] = useState(false);

  // <html lang> follows the chosen language (screen readers use it)
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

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
    const load = () => {
      fetch("/api/live").then((r) => r.json()).then(setLive);
      fetch("/api/alerts").then((r) => r.json()).then((d) => setAlerts(d.alerts ?? []));
      setNow(Date.now());
    };
    load();
    const id = setInterval(load, 5 * 60 * 1000);   // refresh live data every 5 minutes
    return () => clearInterval(id);
  }, []);

  // Replay animation: one 15-minute step per 250 ms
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
    }, 250);
    return () => clearInterval(id);
  }, [playing, replay]);

  const gaugeById = useMemo(() => new Map(gauges.map((g) => [g.id, g])), [gauges]);
  const liveById = useMemo(() => new Map((live?.gauges ?? []).map((g) => [g.site_id, g])), [live]);
  const current = replay?.frames[frame];
  const liveStale = mode === "live" && isStale(live?.generated_at, now);

  // Is this gauge's data too old to show? (replay data is historical, never "stale")
  const gaugeStale = useCallback(
    (gid: string) => mode === "live" && (liveStale || isStale(liveById.get(gid)?.obs_time, now)),
    [mode, liveStale, liveById, now],
  );

  const rawState = useCallback(
    (gid: string | null): number | null => {
      if (!gid) return null;
      if (mode === "replay") return current?.g[gid]?.[0] ?? null;
      return liveById.get(gid)?.state ?? null;
    },
    [mode, current, liveById],
  );

  const stateOf = useCallback(
    (c: Crossing) => displayState(rawState(c.gauge_id), c, c.gauge_id ? gaugeStale(c.gauge_id) : true),
    [rawState, gaugeStale],
  );

  const gaugeLines = useCallback(
    (gid: string) => {
      const g = gaugeById.get(gid);
      if (!g) return "";
      const lines = [`<b>${esc(g.name)}</b>`];
      if (g.threshold_ft !== null) lines.push(`${t.threshold}: ${g.threshold_ft.toFixed(1)} ft`);
      if (mode === "replay" && current?.g[gid]) {
        const [, st, p1, p2, p3] = current.g[gid];
        if (st !== null) {
          lines.push(`${t.level} ${st.toFixed(1)} ft`);
          lines.push(forecastSvg(st, [p1, p2, p3], g.threshold_ft, { title: t.chartTitle, now: t.chartNow, threshold: t.chartThreshold }));
        }
      } else if (mode === "live" && liveById.get(gid)) {
        const l = liveById.get(gid)!;
        lines.push(`${t.level} ${l.stage_ft.toFixed(1)} ft (${fmtLocal(l.obs_time, lang)})`);
        if (gaugeStale(gid)) lines.push(`<i>${t.stale}</i>`);
        else lines.push(forecastSvg(l.stage_ft, [l.pred_1h_ft, l.pred_2h_ft, l.pred_3h_ft], g.threshold_ft,
                                    { title: t.chartTitle, now: t.chartNow, threshold: t.chartThreshold }));
      }
      return lines.join("<br>");
    },
    [gaugeById, mode, current, liveById, gaugeStale, t, lang],
  );

  const crossingPopup = useCallback(
    (c: Crossing, s: number | null, isWatched: boolean) => {
      const label = s === null ? t.unknown : t.states[s];
      const color = s === null ? NO_DATA_COLOR : STATE_COLORS[s];
      const parts = [
        `<b>${esc(c.road) || t.unnamedRoad}</b> ${t.over} ${esc(c.stream) || t.unnamedCreek}`,
        `<span class="muted">${esc(c.type)}, ${t.county(esc(c.county))}</span>`,
        `${t.status}: <span class="pill" style="background:${color};border-color:${s === null ? NO_DATA_STROKE : color}"></span><b>${label}</b>`,
        `<b>${t.notMeasured}</b>`,
      ];
      if (c.gauge_id && gaugeById.get(c.gauge_id)?.threshold_ft != null) {
        parts.push(t.basedOn(c.gauge_dist_km?.toFixed(1) ?? "?", t.how[c.match_quality] ?? c.match_quality));
        if (c.match_quality === "weak" && s === null) parts.push(`<i>${t.weakUnknown}</i>`);
        parts.push(`<div class="popup-gauge">${gaugeLines(c.gauge_id)}</div>`);
      } else {
        parts.push(t.noGauge);
      }
      if (s === 0) parts.push(`<i>${t.noWarningIsNotSafe}</i>`);
      parts.push(`<b class="danger">${t.safetyBanner}</b>`);
      parts.push(`<button data-watch="${esc(c.id)}">${isWatched ? t.unwatch : t.watch}</button>`);
      return parts.join("<br>");
    },
    [t, gaugeById, gaugeLines],
  );

  const gaugePopup = useCallback((gid: string) => `<b>${t.gaugeTitle}</b><br>${gaugeLines(gid)}`, [t, gaugeLines]);

  const shown = useMemo(
    () => crossings.filter((c) => !trustedOnly || c.match_quality !== "weak"),
    [crossings, trustedOnly],
  );
  const counts = useMemo(() => {
    const n = [0, 0, 0, 0, 0];
    for (const c of shown) {
      const s = stateOf(c);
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
      body: JSON.stringify({ contact, crossing_ids: [...watched], lang, website: honeypot }),
    });
    const d = await res.json();
    setSignupMsg(d.ok ? t.signedUp(watched.size) : d.error);
  }

  const rain = mode === "replay" && replay && current && current.r >= 0 ? { grid: replay.grid, values: replay.rain[current.r] } : null;

  // ---- Route guide ----------------------------------------------------------
  const onMapClick = useCallback(
    (p: [number, number]) => {
      if (pick === "start") setRouteStart(p);
      if (pick === "end") setRouteEnd(p);
      setPick(null);
      setRouteRes(null);
    },
    [pick],
  );
  // Crossings the map currently shows orange or red (uses ALL crossings, not just the visible ones)
  const flaggedIds = useMemo(() => crossings.filter((c) => (stateOf(c) ?? -1) >= 2).map((c) => c.id), [crossings, stateOf]);
  async function findRoute() {
    if (!routeStart || !routeEnd) return;
    setRouting(true);
    setRouteRes(null);
    try {
      const r = await fetch("/api/route", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ from: routeStart, to: routeEnd, flagged: flaggedIds }),
      });
      setRouteRes(await r.json());
    } catch {
      setRouteRes({ ok: false });
    } finally {
      setRouting(false);
    }
  }
  const routeView = useMemo(
    () => ({ line: routeRes?.ok ? routeRes.line ?? null : null, start: routeStart, end: routeEnd }),
    [routeRes, routeStart, routeEnd],
  );
  const nwsWarnings = (alerts ?? []).filter((a) => /warning/i.test(a.event));

  return (
    <div className="shell">
      <aside className="panel">
        <header>
          <div className="titlerow">
            <h1>{t.title}</h1>
            <button className="lang" onClick={() => setLang(lang === "en" ? "es" : "en")} lang={lang === "en" ? "es" : "en"}>
              {t.otherLang}
            </button>
          </div>
          <p className="sub">{t.subtitle}</p>
        </header>

        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === "replay"} onClick={() => setMode("replay")}>{t.tabReplay}</button>
          <button role="tab" aria-selected={mode === "live"} onClick={() => { setMode("live"); setPlaying(false); }}>{t.tabLive}</button>
        </div>

        {mode === "replay" && replay && current && (
          <section>
            <div className="clock">{fmtLocal(current.t, lang)} CDT</div>
            <div className="controls">
              <button onClick={() => setPlaying((p) => !p)}>{playing ? t.pause : t.play}</button>
              <input
                type="range" min={0} max={replay.frames.length - 1} value={frame}
                onChange={(e) => { setFrame(+e.target.value); setPlaying(false); }}
                aria-label={t.replayTime}
              />
            </div>
            <p className="note">{t.replayNote}</p>
          </section>
        )}

        {mode === "live" && (
          <section>
            {live && live.gauges.length > 0 && live.generated_at ? (
              <div className="clock">{t.modelRun} {fmtLocal(live.generated_at, lang)}</div>
            ) : (
              <p className="note warn-text">{t.noLive}</p>
            )}
            {live && live.gauges.length > 0 && liveStale && <p className="note warn-text">{t.staleLive}</p>}
            {live?.source === "file-fallback" && <p className="note warn-text">{t.liveFallback}</p>}
          </section>
        )}

        <section>
          <h2>{t.nwsTitle}</h2>
          {alerts === null ? (
            <p className="muted">{t.nwsLoading}</p>
          ) : alerts.length === 0 ? (
            <p className="muted">{t.nwsNone}</p>
          ) : (
            <ul className="alerts">
              {alerts.map((a) => (
                <li key={a.id}><b>{a.event}</b><br /><span className="muted">{a.headline}</span></li>
              ))}
            </ul>
          )}
        </section>

        <section>
          <h2>{t.crossings} ({shown.length})</h2>
          <ul className="legend">
            {t.states.map((l, i) => (
              <li key={l}><span className="dot" style={{ background: STATE_COLORS[i] }} />{l}<b>{counts[i]}</b></li>
            ))}
            <li><span className="dot unknown" style={{ background: NO_DATA_COLOR }} />{t.unknown}<b>{counts[4]}</b></li>
          </ul>
          <p className="note">{t.legendNote}</p>
          <label className="check">
            <input type="checkbox" checked={trustedOnly} onChange={(e) => setTrustedOnly(e.target.checked)} />
            {t.hideWeak}
          </label>
        </section>

        <section>
          <h2>{t.getAlerts}</h2>
          <p className="note">{t.alertsNote} {watched.size}</p>
          <form onSubmit={signup} className="signup">
            {/* Honeypot: hidden from people, bots fill it in and get ignored */}
            <input className="hp" tabIndex={-1} autoComplete="off" value={honeypot} onChange={(e) => setHoneypot(e.target.value)} aria-hidden="true" />
            <input value={contact} onChange={(e) => setContact(e.target.value)} placeholder={t.contactPlaceholder} aria-label={t.contactPlaceholder} />
            <button type="submit" disabled={watched.size === 0 || !contact}>{t.signUp}</button>
          </form>
          <p className="muted">{t.consent}</p>
          {signupMsg && <p className="note">{signupMsg}</p>}
        </section>

        <section>
          <h2>{t.routeTitle}</h2>
          <p className="note route-warn">{t.routeWarn}</p>
          <div className="route-buttons">
            <button onClick={() => setPick("start")} aria-pressed={pick === "start"}>{routeStart ? "A ✓ " : "A: "}{t.routePickStart}</button>
            <button onClick={() => setPick("end")} aria-pressed={pick === "end"}>{routeEnd ? "B ✓ " : "B: "}{t.routePickEnd}</button>
          </div>
          {pick && <p className="note">{t.routeClickMap}</p>}
          <div className="route-buttons">
            <button onClick={findRoute} disabled={!routeStart || !routeEnd || routing}>{routing ? "…" : t.routeFind}</button>
            <button onClick={() => { setRouteStart(null); setRouteEnd(null); setRouteRes(null); setPick(null); }}>{t.routeClear}</button>
          </div>
          {mode === "replay" && <p className="muted">{t.routeReplayNote}</p>}
          {routeRes && !routeRes.ok && <p className="note warn-text">{t.routeError}</p>}
          {routeRes?.ok && (
            <div className="note">
              <p>{t.routeLength(routeRes.miles!.toFixed(1), routeRes.minutes!.toFixed(0))}</p>
              {(routeRes.stillPassesFlagged?.length ?? 0) > 0 ? (
                <p className="warn-text">{t.routeStillPasses(routeRes.stillPassesFlagged!.length)}</p>
              ) : (
                <p>{t.routeAvoided(routeRes.flaggedOnFirstRoute ?? 0)}</p>
              )}
              <p>{t.routeOthers(routeRes.otherCrossingsOnRoute ?? 0)}</p>
              <p className="danger"><b>{t.safetyBanner}</b></p>
            </div>
          )}
        </section>

        <footer className="muted">{t.footer}</footer>
      </aside>

      <div className="mapwrap">
        {/* SAFETY: always visible, can't be dismissed */}
        <div className="banners" role="status">
          <div className="banner safety"><b>{t.safetyBanner}</b> <span>{t.safetyDetail}</span></div>
          {mode === "replay" && <div className="banner replay">{t.replayBanner}</div>}
          {nwsWarnings.length > 0 && (
            <div className="banner nws"><b>{t.nwsBanner}:</b> {nwsWarnings.map((a) => a.event).join(", ")}</div>
          )}
        </div>
        <MapView
          crossings={shown}
          gauges={gauges}
          stateOf={stateOf as (c: Crossing) => RiskState | null}
          crossingPopup={crossingPopup}
          gaugePopup={gaugePopup}
          rain={rain}
          watched={watched}
          onToggleWatch={toggleWatch}
          onMapClick={pick ? onMapClick : undefined}
          route={routeView}
        />
      </div>
    </div>
  );
}
