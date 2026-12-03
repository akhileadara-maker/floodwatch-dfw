"use client";
// Leaflet map. Loaded only in the browser (Leaflet needs `window`).
import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Crossing, Gauge, NO_DATA_COLOR, NO_DATA_STROKE, Replay, STATE_COLORS } from "@/lib/types";

interface Props {
  crossings: Crossing[];
  gauges: Gauge[];
  stateOf: (c: Crossing) => number | null;            // what the crossing SHOWS (null = unknown)
  crossingPopup: (c: Crossing, s: number | null, watched: boolean) => string;
  gaugePopup: (gaugeId: string) => string;
  rain?: { grid: Replay["grid"]; values: number[] } | null;
  watched: Set<string>;
  onToggleWatch: (id: string) => void;
  onMapClick?: (latlon: [number, number]) => void;   // used while picking route points
  route?: { line: [number, number][] | null; start: [number, number] | null; end: [number, number] | null };
}

// Rain in mm/hour -> blue with transparency (0 = invisible)
function rainColor(mm: number): [number, number, number, number] {
  if (mm < 1) return [0, 0, 0, 0];
  const a = Math.min(1, 0.25 + mm / 50);
  const light = Math.max(0, 200 - mm * 4);
  return [light * 0.5, light * 0.8, 255, Math.round(a * 200)];
}

export default function MapView({ crossings, gauges, stateOf, crossingPopup, gaugePopup, rain, watched, onToggleWatch, onMapClick, route }: Props) {
  const mapRef = useRef<L.Map | null>(null);
  const divRef = useRef<HTMLDivElement>(null);
  const crossingLayer = useRef<L.LayerGroup | null>(null);
  const gaugeLayer = useRef<L.LayerGroup | null>(null);
  const rainLayer = useRef<L.ImageOverlay | null>(null);
  const routeLayer = useRef<L.LayerGroup | null>(null);
  const toggleRef = useRef(onToggleWatch);
  const clickRef = useRef(onMapClick);
  useEffect(() => {
    toggleRef.current = onToggleWatch;
    clickRef.current = onMapClick;
  }, [onToggleWatch, onMapClick]);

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
    routeLayer.current = L.layerGroup().addTo(map);
    map.on("click", (e) => clickRef.current?.([e.latlng.lat, e.latlng.lng]));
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
    const sorted = [...crossings].sort((a, b) => (stateOf(a) ?? -1) - (stateOf(b) ?? -1));
    for (const c of sorted) {
      const s = stateOf(c);
      const unknown = s === null;
      const color = unknown ? NO_DATA_COLOR : STATE_COLORS[s];
      const isWatched = watched.has(c.id);
      L.circleMarker([c.lat, c.lon], {
        radius: s !== null && s >= 2 ? 6 : 4,
        color: isWatched ? "#111" : unknown ? NO_DATA_STROKE : color,
        weight: isWatched ? 2.5 : unknown ? 1.2 : 1,
        dashArray: unknown && !isWatched ? "2 2" : undefined,
        fillColor: color,
        fillOpacity: 0.9,
      })
        .bindPopup(crossingPopup(c, s, isWatched), { maxWidth: 300 })
        .addTo(layer);
    }
  }, [crossings, stateOf, crossingPopup, watched]);

  // Gauges as small black triangles
  useEffect(() => {
    const layer = gaugeLayer.current;
    if (!layer) return;
    layer.clearLayers();
    const icon = L.divIcon({ className: "gauge-icon", html: "&#9650;", iconSize: [12, 12] });
    for (const g of gauges) {
      L.marker([g.lat, g.lon], { icon }).bindPopup(gaugePopup(g.id), { maxWidth: 300 }).addTo(layer);
    }
  }, [gauges, gaugePopup]);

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

  // Route guide: line + start/end markers
  useEffect(() => {
    const layer = routeLayer.current;
    if (!layer) return;
    layer.clearLayers();
    if (!route) return;
    if (route.line) L.polyline(route.line, { color: "#1c7ed6", weight: 5, opacity: 0.75, dashArray: "10 6" }).addTo(layer);
    const pin = (p: [number, number], label: string) =>
      L.marker(p, { icon: L.divIcon({ className: "route-pin", html: label, iconSize: [22, 22] }) }).addTo(layer);
    if (route.start) pin(route.start, "A");
    if (route.end) pin(route.end, "B");
  }, [route]);

  useEffect(() => {
    divRef.current?.classList.toggle("picking", !!onMapClick);
  }, [onMapClick]);

  return <div ref={divRef} className="map" />;
}
