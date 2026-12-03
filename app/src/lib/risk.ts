// What a crossing SHOWS, given its gauge's model state. Safety rules live here
// so the map, the legend counts and the alerts all agree.
import type { Crossing } from "./types";

export const STALE_HOURS = 3;

/**
 * raw: the gauge's state (0 no warning, 1 rising, 2 flood forecast, 3 at flood level)
 * Returns null = "Unknown". Rules:
 *  1. No gauge data, or data older than STALE_HOURS -> Unknown (never a calm color).
 *  2. A crossing whose gauge is on a DIFFERENT creek (weak match) never shows the
 *     calm states (0, 1): we have no evidence about its own creek. It still shows
 *     orange/red when that nearby gauge is forecast to flood or is flooding.
 */
export function displayState(raw: number | null | undefined, c: Crossing, stale: boolean): number | null {
  if (raw === null || raw === undefined || stale) return null;
  if (c.match_quality === "weak" && raw < 2) return null;
  return raw;
}

export function isStale(obsTimeIso: string | null | undefined, now = Date.now()): boolean {
  if (!obsTimeIso) return true;
  return now - new Date(obsTimeIso).getTime() > STALE_HOURS * 3600 * 1000;
}
