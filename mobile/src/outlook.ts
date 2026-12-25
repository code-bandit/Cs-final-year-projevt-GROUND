// Two-week outlook logic (D-033), kept free of React and native modules so it can be checked on its own.
// The phone finds its own area: the server sends every area's levels and never receives the location.

import type { Language } from "./api";

export type Level = "unknown" | "none" | "watch" | "yellow" | "amber" | "red";
export type Hazard = "flood" | "heat";

export interface OutlookDay { date: string; windowStart: string; windowEnd: string; leadDays: number; confidence: string }
export interface OutlookCell { cellId: string; area: string | null; lat: number | null; lon: number | null }
export interface OutlookLevel {
  cellId: string; hazard: Hazard; date: string; level: Level; previous: Level | null; probability: number | null;
  confidence: string; leadDays: number; operatorWarning: boolean;
}
export interface Outlook {
  issuedAt: string | null; notice: string; language: Language;
  days: OutlookDay[]; cells: OutlookCell[]; levels: OutlookLevel[];
  dataNotice?: string | null;   // set when tonight's outlook was made with reduced inputs (QA D-01)
}

export const LEVELS: Level[] = ["unknown", "none", "watch", "yellow", "amber", "red"];
export const rank = (l: Level | null | undefined) => (l ? Math.max(0, LEVELS.indexOf(l)) : 0);

/** Lowest level that sends an alarm: Watch is too frequent to alarm on (flood Watch covers most dry days). */
export const ALARM_FROM: Level = "yellow";

/** Heat Warnings cover about 1 area-day in 10 but are rarely dangerous, so a heat alarm also needs a calibrated
 *  probability of at least this (D-041, chosen on the development season). Operator warnings always alarm. */
export const HEAT_ALARM_MIN_P = 0.2;

export function alarming(l: Pick<OutlookLevel, "hazard" | "level" | "probability" | "operatorWarning">): boolean {
  if (rank(l.level) < rank(ALARM_FROM)) return false;
  if (l.hazard !== "heat" || l.operatorWarning || l.probability == null) return true;
  return l.probability >= HEAT_ALARM_MIN_P;
}

const R = 6371; // km
export function distanceKm(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const rad = Math.PI / 180;
  const dLat = (bLat - aLat) * rad, dLon = (bLon - aLon) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

/** The area whose centre is nearest (for a hexagon grid the nearest centre is the containing hexagon), or null
 *  when the phone is more than `maxKm` from every centre, i.e. outside the pilot area. */
export function nearestCell(cells: OutlookCell[], lat: number, lon: number, maxKm = 1.0): OutlookCell | null {
  let best: OutlookCell | null = null, bestD = Infinity;
  for (const c of cells) {
    if (c.lat == null || c.lon == null) continue;
    const d = distanceKm(lat, lon, c.lat, c.lon);
    if (d < bestD) { best = c; bestD = d; }
  }
  return bestD <= maxKm ? best : null;
}

export interface DayRow { day: OutlookDay; flood?: OutlookLevel; heat?: OutlookLevel }

export function forCell(o: Outlook, cellId: string): DayRow[] {
  return o.days.map((day) => ({
    day,
    flood: o.levels.find((l) => l.cellId === cellId && l.hazard === "flood" && l.date === day.date),
    heat: o.levels.find((l) => l.cellId === cellId && l.hazard === "heat" && l.date === day.date),
  }));
}

export type AlertKind = "tomorrow" | "raised" | "lowered";
export interface Alert { key: string; kind: AlertKind; hazard: Hazard; date: string; level: Level; from: Level | null }

/** What to tell the resident after a refresh, given what the phone last told them (`told`: key -> level).
 *  - tomorrow: the final (lead 1) level for the next day, once per date and level, if it is at least ALARM_FROM;
 *  - raised:   a later day rose to ALARM_FROM or above since the phone last told them;
 *  - lowered:  a day they were alarmed about dropped below ALARM_FROM ("stood down").
 *  Keys are "<hazard>|<date>". */
export function alertsFor(rows: DayRow[], told: Record<string, Level>): Alert[] {
  const out: Alert[] = [];
  for (const r of rows) {
    for (const l of [r.flood, r.heat]) {
      if (!l) continue;
      const key = `${l.hazard}|${l.date}`;
      const finalKey = `final|${key}`;
      const before = told[finalKey] ?? told[key] ?? null;
      const now = rank(l.level), was = rank(before), min = rank(ALARM_FROM), on = alarming(l);
      if (l.leadDays <= 1 && l.confidence === "final") {
        // The night-before alarm: its own key, so earlier "raised" alerts never suppress it.
        if (on && told[finalKey] !== l.level)
          out.push({ key: finalKey, kind: "tomorrow", hazard: l.hazard, date: l.date, level: l.level, from: before });
        else if (!on && was >= min && before !== l.level)
          out.push({ key: finalKey, kind: "lowered", hazard: l.hazard, date: l.date, level: l.level, from: before });
      } else if (on && now > was) {
        out.push({ key, kind: "raised", hazard: l.hazard, date: l.date, level: l.level, from: before });
      } else if (was >= min && !on && before !== l.level) {
        out.push({ key, kind: "lowered", hazard: l.hazard, date: l.date, level: l.level, from: before });
      }
    }
  }
  return out;
}

const T = {
  en: {
    flood: "flood", heat: "heat",
    level: { unknown: "No data", none: "No alert", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `${lv} ${hz} level for ${area} on ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `${hz} outlook raised to ${lv} for ${area} on ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `${hz} outlook lowered to ${lv} for ${area} on ${date}`,
    body: "Automatic forecast, not checked by an operator. Open GROUND for advice. Emergency: 112 or 767.",
  },
  pcm: {
    flood: "flood", heat: "heat",
    level: { unknown: "No data", none: "No alert", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `${lv} ${hz} level for ${area} on ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `${hz} outlook don go up to ${lv} for ${area} on ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `${hz} outlook don come down to ${lv} for ${area} on ${date}`,
    body: "Na machine forecast, nobody check am. Open GROUND for advice. Emergency: 112 or 767.",
  },
  yo: {
    flood: "ìkún omi", heat: "ooru",
    level: { unknown: "Kò sí dátà", none: "Kò sí ìkìlọ̀", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `Ìpele ${hz} ${lv} fún ${area} ní ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `Àsọtẹ́lẹ̀ ${hz} ti gòkè sí ${lv} fún ${area} ní ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `Àsọtẹ́lẹ̀ ${hz} ti wálẹ̀ sí ${lv} fún ${area} ní ${date}`,
    body: "Ẹ̀rọ ló sọ àsọtẹ́lẹ̀ yìí; ẹnikẹ́ni kò tíì yẹ̀ ẹ́ wò. Ẹ ṣí GROUND fún ìmọ̀ràn. Pàjáwìrì: 112 tàbí 767.",
  },
} as const;

export const levelName = (lang: Language, l: Level) => T[lang].level[l];
export const hazardName = (lang: Language, h: Hazard) => T[lang][h];

export function alertText(lang: Language, a: Alert, area: string): { title: string; body: string } {
  const t = T[lang];
  const day = new Date(`${a.date}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "Africa/Lagos" });
  const title = t[a.kind](levelName(lang, a.level), t[a.hazard], area, day);
  return { title: title.charAt(0).toUpperCase() + title.slice(1), body: t.body };
}
