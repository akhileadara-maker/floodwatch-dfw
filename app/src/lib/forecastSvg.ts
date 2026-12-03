// Tiny inline SVG for a popup: gauge level now and the 1, 2, 3 h forecasts,
// with the high-water threshold as a dashed red line. Returns an SVG string.
export function forecastSvg(
  now: number,
  preds: (number | null)[],
  threshold: number | null,
  labels: { title: string; now: string; threshold: string },
): string {
  const pts = [now, ...preds].map((v, i) => ({ i, v }));
  const vals = [now, ...preds.filter((p): p is number => p !== null), ...(threshold !== null ? [threshold] : [])];
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const pad = Math.max(0.3, (hi - lo) * 0.15);
  lo -= pad;
  hi += pad;
  const W = 240, H = 96, L = 34, R = 8, T = 16, B = 18;
  const x = (i: number) => L + (i * (W - L - R)) / 3;
  const y = (v: number) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const line = pts.filter((p) => p.v !== null).map((p) => `${x(p.i)},${y(p.v as number)}`).join(" ");
  const thr = threshold !== null
    ? `<line x1="${L}" x2="${W - R}" y1="${y(threshold)}" y2="${y(threshold)}" stroke="#c92a2a" stroke-dasharray="4 3"/>` +
      `<text x="${W - R}" y="${y(threshold) - 3}" font-size="9" text-anchor="end" fill="#c92a2a">${labels.threshold} ${threshold.toFixed(1)}</text>`
    : "";
  const dots = pts
    .filter((p) => p.v !== null)
    .map((p) => {
      const over = threshold !== null && (p.v as number) >= threshold;
      return `<circle cx="${x(p.i)}" cy="${y(p.v as number)}" r="3" fill="${p.i === 0 ? "#1c2127" : over ? "#c92a2a" : "#f76707"}"/>`;
    })
    .join("");
  const xl = ["0", "+1h", "+2h", "+3h"]
    .map((s, i) => `<text x="${x(i)}" y="${H - 4}" font-size="9" text-anchor="middle" fill="#4a5560">${i === 0 ? labels.now : s}</text>`)
    .join("");
  const yl = [hi - pad, lo + pad]
    .map((v) => `<text x="${L - 4}" y="${y(v) + 3}" font-size="9" text-anchor="end" fill="#4a5560">${v.toFixed(1)}</text>`)
    .join("");
  return (
    `<div class="fchart"><div class="fchart-title">${labels.title}</div>` +
    `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${labels.title}">` +
    `<line x1="${L}" x2="${L}" y1="${T}" y2="${H - B}" stroke="#c3cad2"/>` +
    thr + `<polyline points="${line}" fill="none" stroke="#f76707" stroke-width="1.6"/>` + dots + xl + yl +
    `</svg></div>`
  );
}
