// Every piece of text the app shows, in one place, so it can be translated.
// SAFETY: wording here is deliberate. Never describe a crossing or route as "safe".
export type Lang = "en";

const en = {
  title: "FloodWatch DFW",
  subtitle: "Forecasts which creeks near low-water crossings may reach high water in the next 1 to 3 hours.",
  safetyBanner: "Never drive into water. Turn Around, Don’t Drown.",
  safetyDetail: "Student research forecast, not an official warning. Crossings are not measured directly. Follow official warnings and road closures.",
  replayBanner: "HISTORICAL REPLAY of Aug 21–22, 2022. Not current conditions.",
  tabReplay: "Replay: Aug 2022 flood",
  tabLive: "Live",
  play: "Play",
  pause: "Pause",
  replayTime: "Replay time",
  replayNote: "Each hour, the model sees only data that existed at that moment. Blue = rain in the past hour (NOAA MRMS radar).",
  modelRun: "Model run",
  noLive: "No live forecast is available right now. Treat every crossing as unknown.",
  staleLive: "The live forecast is out of date. Crossings are shown as unknown.",
  nwsTitle: "National Weather Service alerts (official)",
  nwsLoading: "Loading…",
  nwsNone: "No active NWS alerts for DFW counties.",
  nwsBanner: "Official NWS alert in effect",
  crossings: "Crossings",
  legendNote: "Colors are a forecast for the nearest stream gauge, not a measurement of the road.",
  hideWeak: "Hide crossings with no gauge on the same creek",
  getAlerts: "Get alerts",
  alertsNote: "Click crossings on the map and choose “Watch this crossing”. Watching:",
  contactPlaceholder: "Phone (10 digits) or email",
  signUp: "Sign up",
  consent: "We’ll only message you about crossings you pick. Alerts can be late or wrong, and a missing alert never means a road is passable. Reply STOP to texts or use the unsubscribe link in emails.",
  footer: "Data: USGS Water Data API, NOAA MRMS, NWS, TxGIO low-water crossing inventory, OpenStreetMap.",
  // States (index = risk state). No green anywhere: "no warning" is not "safe".
  states: ["No forecast warning", "Water rising", "Flood forecast within 3 h", "Gauge at flood level now"],
  unknown: "Unknown (no usable gauge data)",
  // Popup
  unnamedRoad: "Unnamed road",
  unnamedCreek: "unnamed creek",
  over: "over",
  county: "County",
  status: "Status",
  notMeasured: "This crossing is not measured directly.",
  basedOn: (km: string, how: string) => `Status comes from a USGS stream gauge ${km} km away (${how}).`,
  how: { good: "same creek", fair: "same river network, different creek name", weak: "a different creek nearby" } as Record<string, string>,
  noGauge: "No usable USGS gauge is close enough to forecast this crossing.",
  weakUnknown: "There is no gauge on this creek, so “no warning” can’t be shown here.",
  noWarningIsNotSafe: "“No forecast warning” does not mean the road is passable.",
  watch: "Watch this crossing",
  unwatch: "Stop watching",
  gaugeTitle: "USGS stream gauge",
  threshold: "High-water threshold",
  level: "Level",
  predMax: "highest forecast in next 3 h",
  stale: "Last reading is more than 3 hours old: shown as unknown.",
  // Sign-up results
  signedUp: (n: number) => `Signed up for ${n} crossing(s).`,
};

export type Dict = typeof en;
export const DICTS: Record<Lang, Dict> = { en };
