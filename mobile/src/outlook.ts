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
  risk?: Risk;                  // resident category from the API (D-043); missing means unavailable
  previousRisk?: Risk | null;   // the category the previous evening's outlook gave this day
}

/** Resident risk categories (D-043). The API decides them from configs/risk_bands.json; the app never does. */
export type Risk = "none" | "low" | "moderate" | "high" | "very_high" | "unavailable";
export const RISKS: Risk[] = ["none", "low", "moderate", "high", "very_high"];
export const riskRank = (r: string | null | undefined) => (r ? RISKS.indexOf(r as Risk) : -1);   // -1: unavailable
export interface Band { low: number; moderate: number; high: number; very_high: number }
export interface RiskInfo {
  thresholds: Record<string, Band>; alertFrom: Risk;
  names: Record<Risk, string>; statuses: Record<Risk, string>;
}

export interface Outlook {
  issuedAt: string | null; notice: string; language: Language;
  days: OutlookDay[]; cells: OutlookCell[]; levels: OutlookLevel[];
  dataNotice?: string | null;   // set when tonight's outlook was made with reduced inputs (QA D-01)
  stale?: boolean;              // the latest outlook is more than 36 hours old
  risk?: RiskInfo | null;
}

export const LEVELS: Level[] = ["unknown", "none", "watch", "yellow", "amber", "red"];
export const rank = (l: Level | null | undefined) => (l ? Math.max(0, LEVELS.indexOf(l)) : 0);

/** The level's category; a level without one (older server, missing data) is unavailable, never "none". */
export const riskOf = (l?: Pick<OutlookLevel, "risk"> | null): Risk => l?.risk ?? "unavailable";

/** Category an alarm is about: an operator-activated warning counts as at least High (Very high for Red).
 *  Same rule as RiskBands.ForAlarm on the server. */
export function alarmCategory(l: Pick<OutlookLevel, "risk" | "level" | "operatorWarning">): Risk {
  const c = riskOf(l);
  if (!l.operatorWarning) return c;
  const op: Risk = l.level === "red" ? "very_high" : "high";
  return riskRank(c) >= riskRank(op) ? c : op;
}

/** Alarms start at the API's alert_from category (Moderate): Negligible and Low never alarm (D-043). */
export const alarming = (l: Pick<OutlookLevel, "risk" | "level" | "operatorWarning">, alertFrom: Risk = "moderate") =>
  riskRank(alarmCategory(l)) >= riskRank(alertFrom);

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
export interface Alert { key: string; kind: AlertKind; hazard: Hazard; date: string; level: Risk; from: string | null }

/** What to tell the resident after a refresh, given what the phone last told them (`told`: key -> category).
 *  Same rules as PushService.AlertsFor on the server:
 *  - tomorrow: the final (lead 1) day, once per date and category, if it is at the alarm category or above;
 *  - raised:   a later day rose to the alarm category or above since the phone last told them;
 *  - lowered:  a day they were alarmed about dropped below it ("stood down").
 *  Keys are "<hazard>|<date>". Old stored values (level names) are read as "not alarmed". */
export function alertsFor(rows: DayRow[], told: Record<string, string>, alertFrom: Risk = "moderate"): Alert[] {
  const out: Alert[] = [];
  for (const r of rows) {
    for (const l of [r.flood, r.heat]) {
      if (!l) continue;
      const key = `${l.hazard}|${l.date}`;
      const finalKey = `final|${key}`;
      const before = told[finalKey] ?? told[key] ?? null;
      const cat = alarmCategory(l);
      const now = riskRank(cat), was = riskRank(before);
      const on = now >= riskRank(alertFrom), wasOn = before != null && was >= riskRank(alertFrom);
      if (l.leadDays <= 1 && l.confidence === "final") {
        if (on && told[finalKey] !== cat)
          out.push({ key: finalKey, kind: "tomorrow", hazard: l.hazard, date: l.date, level: cat, from: before });
        else if (!on && wasOn && before !== cat)
          out.push({ key: finalKey, kind: "lowered", hazard: l.hazard, date: l.date, level: cat, from: before });
      } else if (on && now > was) {
        out.push({ key, kind: "raised", hazard: l.hazard, date: l.date, level: cat, from: before });
      } else if (wasOn && !on && before !== cat) {
        out.push({ key, kind: "lowered", hazard: l.hazard, date: l.date, level: cat, from: before });
      }
    }
  }
  return out;
}

/** The overall message for one day (Current outlook card). Elevated = at or above Moderate. */
export type SummaryKind = "unavailable" | "partial" | "calm" | "one" | "both";
export function summarise(flood: Risk, heat: Risk): { kind: SummaryKind; elevated: Hazard[]; missing: Hazard[] } {
  const pairs: [Hazard, Risk][] = [["flood", flood], ["heat", heat]];
  const elevated = pairs.filter(([, r]) => riskRank(r) >= riskRank("moderate")).map(([h]) => h);
  const missing = pairs.filter(([, r]) => r === "unavailable").map(([h]) => h);
  const kind: SummaryKind = missing.length === 2 ? "unavailable" : elevated.length === 2 ? "both"
    : elevated.length === 1 ? "one" : missing.length === 1 ? "partial" : "calm";
  return { kind, elevated, missing };
}

/** "today" / "tomorrow" for a day's date (yyyy-mm-dd) seen from `now` in Lagos time, else null. */
export function relativeDay(date: string, now: Date = new Date()): "today" | "tomorrow" | null {
  const lagos = new Date(now.getTime() + 3600_000).toISOString().slice(0, 10);       // Lagos is UTC+1, no DST
  const next = new Date(Date.parse(`${lagos}T00:00:00Z`) + 86400_000).toISOString().slice(0, 10);
  return date === lagos ? "today" : date === next ? "tomorrow" : null;
}

const T = {
  en: {
    flood: "flood", heat: "heat",
    level: { unknown: "No data", none: "No alert", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    risk: { none: "none", low: "low", moderate: "moderate", high: "high", very_high: "very high", unavailable: "unknown" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `${lv} ${hz} risk for ${area} on ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `${hz} risk raised to ${lv} for ${area} on ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `${hz} risk lowered to ${lv} for ${area} on ${date}`,
    body: "Automatic forecast, not checked by an operator. Open GROUND for advice. Emergency: 112 or 767.",
  },
  pcm: {
    flood: "flood", heat: "heat",
    level: { unknown: "No data", none: "No alert", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    risk: { none: "none", low: "small", moderate: "medium", high: "high", very_high: "very high", unavailable: "unknown" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `${lv} ${hz} risk for ${area} on ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `${hz} risk don go up to ${lv} for ${area} on ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `${hz} risk don come down to ${lv} for ${area} on ${date}`,
    body: "Na machine forecast, nobody check am. Open GROUND for advice. Emergency: 112 or 767.",
  },
  yo: {
    flood: "ìkún omi", heat: "ooru",
    level: { unknown: "Kò sí dátà", none: "Kò sí ìkìlọ̀", watch: "Watch", yellow: "Yellow", amber: "Amber", red: "Red" },
    risk: { none: "kò sí", low: "kékeré", moderate: "àárín", high: "gíga", very_high: "gíga púpọ̀", unavailable: "àìmọ̀" },
    tomorrow: (lv: string, hz: string, area: string, date: string) => `Ewu ${hz} ${lv} fún ${area} ní ${date}`,
    raised: (lv: string, hz: string, area: string, date: string) => `Ewu ${hz} ti gòkè sí ${lv} fún ${area} ní ${date}`,
    lowered: (lv: string, hz: string, area: string, date: string) => `Ewu ${hz} ti wálẹ̀ sí ${lv} fún ${area} ní ${date}`,
    body: "Ẹ̀rọ ló sọ àsọtẹ́lẹ̀ yìí; ẹnikẹ́ni kò tíì yẹ̀ ẹ́ wò. Ẹ ṣí GROUND fún ìmọ̀ràn. Pàjáwìrì: 112 tàbí 767.",
  },
} as const;

export const levelName = (lang: Language, l: Level) => T[lang].level[l];
export const hazardName = (lang: Language, h: Hazard) => T[lang][h];

export function alertText(lang: Language, a: Alert, area: string): { title: string; body: string } {
  const t = T[lang];
  const day = new Date(`${a.date}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "Africa/Lagos" });
  const title = t[a.kind](t.risk[a.level], t[a.hazard], area, day);
  return { title: title.charAt(0).toUpperCase() + title.slice(1), body: t.body };
}
