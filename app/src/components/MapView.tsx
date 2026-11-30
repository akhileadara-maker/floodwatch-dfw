"use client";
// Leaflet map. Loaded only in the browser (Leaflet needs `window`).
import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Crossing, Gauge, NO_DATA_COLOR, Replay, STATE_COLORS, STATE_LABELS } from "@/lib/types";

interface Props {
  crossings: Crossing[];
  gauges: Gauge[];
  stateOf: (gaugeId: string | null) => number | null; // risk state for a crossing's gauge
  gaugeInfo: (gaugeId: string) => string;            // popup text for a gauge
  rain?: { grid: Replay["grid"]; values: number[] } | null;
  watched: Set<string>;
  onToggleWatch: (id: string) => void;
}

// Rain in mm/hour -> blue with transparency (0 = invisible)
function rainColor(mm: number): [number, number, number, number] {
  if (mm < 1) return [0, 0, 0, 0];
  const a = Math.min(1, 0.25 + mm / 50);
  const light = Math.max(0, 200 - mm * 4);
  return [light * 0.5, light * 0.8, 255, Math.round(a * 200)];
}

export default function MapView({ crossings, gauges, stateOf, gaugeInfo, rain, watched, onToggleWatch }: Props) {
  const mapRef = useRef<L.Map | null>(null);
  const divRef = useRef<HTMLDivElement>(null);
  const crossingLayer = useRef<L.LayerGroup | null>(null);
  const gaugeLayer = useRef<L.LayerGroup | null>(null);
  const rainLayer = useRef<L.ImageOverlay | null>(null);
  const toggleRef = useRef(onToggleWatch);
  useEffect(() => {
    toggleRef.current = onToggleWatch;
  }, [onToggleWatch]);

  // Create the map once
  useEffect(() => {
    if (!divRef.current || mapRef.current) return;
    const map = L.map(divRef.current, { preferCanvas: true }).setView([32.85, -97.0], 10);
    // OpenStreetMap's free tiles (fine for light use; CARTO's now needs a key).
    // Faded with CSS (.basemap) so the colored crossings stand out.
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
      className: "basemap",
    }).addTo(map);
    crossingLayer.current = L.layerGroup().addTo(map);
    gaugeLayer.current = L.layerGroup().addTo(map);
    // Popup buttons call back into React through a delegated click handler
    map.getContainer().addEventListener("click", (e) => {
      const t = e.target as HTMLElement;
      if (t.dataset.watch) toggleRef.current(t.dataset.watch);
    });
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Redraw crossings whenever states change
  useEffect(() => {
    const layer = crossingLayer.current;
    if (!layer) return;
    layer.clearLayers();
    // Draw calm crossings first so risky ones sit on top
    const sorted = [...crossings].sort((a, b) => (stateOf(a.gauge_id) ?? -1) - (stateOf(b.gauge_id) ?? -1));
    for (const c of sorted) {
      const s = stateOf(c.gauge_id);
      const color = s === null ? NO_DATA_COLOR : STATE_COLORS[s];
      const isWatched = watched.has(c.id);
      L.circleMarker([c.lat, c.lon], {
        radius: s !== null && s >= 2 ? 6 : 4,
        color: isWatched ? "#111" : color,
        weight: isWatched ? 2.5 : 1,
        fillColor: color,
        fillOpacity: 0.9,
      })
        .bindPopup(
          `<b>${c.road || "Unnamed road"}</b> over ${c.stream || "unnamed creek"}<br>` +
            `${c.type}, ${c.county} County<br>` +
            `Status: <b>${s === null ? "no gauge data" : STATE_LABELS[s]}</b><br>` +
            `Gauge: ${c.gauge_id ? gaugeInfo(c.gauge_id) : "none within 15 km"}<br>` +
            `Gauge match: ${c.match_quality} (${c.match_type.replaceAll("_", " ")})<br>` +
            `<button data-watch="${c.id}">${isWatched ? "Stop watching" : "Watch this crossing"}</button>`,
        )
        .addTo(layer);
    }
  }, [crossings, stateOf, gaugeInfo, watched]);

  // Gauges as small black triangles
  useEffect(() => {
    const layer = gaugeLayer.current;
    if (!layer) return;
    layer.clearLayers();
    const icon = L.divIcon({ className: "gauge-icon", html: "&#9650;", iconSize: [12, 12] });
    for (const g of gauges) {
      L.marker([g.lat, g.lon], { icon }).bindPopup(`<b>USGS gauge</b><br>${gaugeInfo(g.id)}`).addTo(layer);
    }
  }, [gauges, gaugeInfo]);

  // Rain overlay: paint the grid into a small canvas, stretch it over the map
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    rainLayer.current?.remove();
    rainLayer.current = null;
    if (!rain) return;
    const { rows, cols, north, south, west, east } = rain.grid;
    const canvas = document.createElement("canvas");
    canvas.width = cols;
    canvas.height = rows;
    const ctx = canvas.getContext("2d")!;
    const img = ctx.createImageData(cols, rows);
    rain.values.forEach((mm, i) => {
      const [r, g, b, a] = rainColor(mm);
      img.data.set([r, g, b, a], i * 4);
    });
    ctx.putImageData(img, 0, 0);
    // Grid values are cell centers; pad by half a cell so edges line up
    const dLat = (north - south) / (rows - 1) / 2;
    const dLon = (east - west) / (cols - 1) / 2;
    rainLayer.current = L.imageOverlay(canvas.toDataURL(), [[south - dLat, west - dLon], [north + dLat, east + dLon]], {
      opacity: 0.8,
      interactive: false,
    }).addTo(map);
    rainLayer.current.bringToBack();
  }, [rain]);

  return <div ref={divRef} className="map" />;
}
