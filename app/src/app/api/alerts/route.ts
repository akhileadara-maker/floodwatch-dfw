// Active National Weather Service alerts for the DFW counties, live from api.weather.gov.
// County zone codes: Dallas, Tarrant, Collin, Denton, Rockwall, Ellis, Johnson, Kaufman, Parker.
const ZONES = ["TXC113", "TXC439", "TXC085", "TXC121", "TXC397", "TXC139", "TXC251", "TXC257", "TXC367"];

interface NwsFeature {
  properties: { id: string; event: string; headline: string; severity: string; areaDesc: string; onset: string; ends: string | null; expires: string };
}

export async function GET() {
  try {
    const res = await fetch(`https://api.weather.gov/alerts/active?zone=${ZONES.join(",")}`, {
      // NWS asks every client to identify itself
      headers: { "User-Agent": "FloodWatchDFW student research project", Accept: "application/geo+json" },
      next: { revalidate: 120 }, // reuse for 2 minutes
    });
    if (!res.ok) return Response.json({ ok: false, status: res.status, alerts: [] });
    const data = await res.json();
    const alerts = (data.features as NwsFeature[]).map((f) => ({
      id: f.properties.id,
      event: f.properties.event,
      headline: f.properties.headline,
      severity: f.properties.severity,
      areas: f.properties.areaDesc,
      onset: f.properties.onset,
      ends: f.properties.ends ?? f.properties.expires,
    }));
    return Response.json({ ok: true, alerts });
  } catch (e) {
    return Response.json({ ok: false, error: String(e), alerts: [] });
  }
}
