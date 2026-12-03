// Route guide (Round 2, item 9). A GUIDE ONLY: it avoids the crossings that the
// model flags right now (warning or flooding) and reports any it could not avoid.
// It knows nothing about other flooded roads, so it never calls a route "safe".
//
// Free OpenStreetMap routing: the FOSSGIS Valhalla server (no key needed).
// We avoid a small square (+-30 m) around each flagged crossing: every road
// segment inside it is excluded. (Excluding just a point did not work in testing:
// Valhalla snapped the point to a different road.) Valhalla limits how much
// polygon area we can send, so instead of sending every flagged crossing we route,
// find flagged crossings ON the route, avoid those, and route again (up to 5 rounds).
import { readFile } from "fs/promises";
import path from "path";
import { decodePolyline6, distToLineM } from "@/lib/geo";

const VALHALLA = "https://valhalla1.openstreetmap.de/route";
export const maxDuration = 120;   // the free server can be slow; allow a few rounds
const NEAR_M = 30;          // a crossing within 30 m of the route counts as "on" it
const HALF_M = 30;          // half-size of the square avoided around each flagged crossing
const MAX_EXCLUDE = 25;     // 25 squares x 240 m perimeter stays under Valhalla's 10 km limit
const ROUNDS = 5;
const BOX = { s: 31.9, n: 33.8, w: -98.2, e: -95.8 }; // DFW area (with margin)

type LatLon = [number, number];
interface C { id: string; lat: number; lon: number }

async function valhalla(from: LatLon, to: LatLon, exclude: C[]) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 45000);
  try {
    const r = await fetch(VALHALLA, {
      method: "POST",
      signal: ctl.signal,
      headers: { "Content-Type": "application/json", "User-Agent": "FloodWatchDFW student research project" },
      body: JSON.stringify({
        locations: [{ lat: from[0], lon: from[1] }, { lat: to[0], lon: to[1] }],
        costing: "auto",
        exclude_polygons: exclude.map((c) => square(c)),
        units: "miles",
      }),
    });
    if (!r.ok) throw new Error(`routing ${r.status}`);
    const d = await r.json();
    return {
      line: d.trip.legs.flatMap((l: { shape: string }) => decodePolyline6(l.shape)) as LatLon[],
      miles: d.trip.summary.length as number,
      minutes: d.trip.summary.time / 60,
    };
  } finally {
    clearTimeout(timer);
  }
}

function square(c: C): [number, number][] {
  const dLat = HALF_M / 111320;
  const dLon = HALF_M / (111320 * Math.cos((c.lat * Math.PI) / 180));
  return [
    [c.lon - dLon, c.lat - dLat], [c.lon + dLon, c.lat - dLat], [c.lon + dLon, c.lat + dLat],
    [c.lon - dLon, c.lat + dLat], [c.lon - dLon, c.lat - dLat],
  ];
}

const inBox = (p: unknown): p is LatLon =>
  Array.isArray(p) && p.length === 2 && typeof p[0] === "number" && typeof p[1] === "number" &&
  p[0] > BOX.s && p[0] < BOX.n && p[1] > BOX.w && p[1] < BOX.e;

export async function POST(req: Request) {
  let body: { from?: unknown; to?: unknown; flagged?: unknown };
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "bad request" }, { status: 400 });
  }
  if (!inBox(body.from) || !inBox(body.to)) return Response.json({ ok: false, error: "points must be in the DFW area" }, { status: 400 });
  const flaggedIds = new Set(
    (Array.isArray(body.flagged) ? body.flagged : []).filter((s): s is string => typeof s === "string" && /^LWC-\d+$/.test(s)).slice(0, 2000),
  );
  const all: C[] = JSON.parse(await readFile(path.join(process.cwd(), "public/data/crossings.json"), "utf8"));
  const flagged = all.filter((c) => flaggedIds.has(c.id));
  const near = (line: LatLon[], cs: C[]) => cs.filter((c) => distToLineM([c.lat, c.lon], line) <= NEAR_M);

  try {
    const exclude: C[] = [];
    let route = await valhalla(body.from, body.to, exclude);
    const firstHits = near(route.line, flagged).length;
    for (let i = 0; i < ROUNDS; i++) {
      const hits = near(route.line, flagged).filter((c) => !exclude.includes(c));
      if (hits.length === 0 || exclude.length + hits.length > MAX_EXCLUDE) break;
      exclude.push(...hits);
      route = await valhalla(body.from, body.to, exclude);
    }
    const still = near(route.line, flagged);
    const others = near(route.line, all.filter((c) => !flaggedIds.has(c.id)));
    return Response.json({
      ok: true,
      line: route.line,
      miles: route.miles,
      minutes: route.minutes,
      flaggedOnFirstRoute: firstHits,
      stillPassesFlagged: still.map((c) => c.id),
      otherCrossingsOnRoute: others.length,
    });
  } catch {
    return Response.json({ ok: false, error: "routing service unavailable" }, { status: 502 });
  }
}
