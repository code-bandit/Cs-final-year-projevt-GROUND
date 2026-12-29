import { StatusBar } from "expo-status-bar";
import * as Location from "expo-location";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ComponentRef, ReactNode } from "react";
import {
  ActivityIndicator, Image, Modal, Platform, Pressable, RefreshControl, SafeAreaView, ScrollView, StyleSheet, Switch, Text, TextInput, View,
} from "react-native";
import { enableAlarms, refreshAndNotify, SavedCell, settings, syncPush } from "./src/alerts";
import { AdvisorAnswer, api, DEFAULT_API, Language, lagosTime, PublicWarning } from "./src/api";
import { BusyError, TimeoutError } from "./src/http";
import { needsHomeScreen } from "./src/webpush";
import { strings } from "./src/strings";
import {
  Band, DayRow, forCell, Hazard, nearestCell, Outlook as OutlookData, OutlookCell, OutlookLevel, relativeDay, Risk, RISKS,
  riskOf, riskRank, summarise,
} from "./src/outlook";
import { Banner, Button, C, Card, Empty, hazardIcon, Icon, IconName, RISK, SectionTitle, SEVERITY, u } from "./src/ui";

// Landing page redesign and risk communication (D-043): Overview, Warnings, Map, Ask, About; Report stays reachable
// from Overview and Warnings. Every risk category shown here comes from the API (configs/risk_bands.json).
type Tab = "overview" | "warnings" | "map" | "ask" | "about";

const LANGS: { code: Language; label: string }[] = [
  { code: "en", label: "English" }, { code: "pcm", label: "Pidgin" }, { code: "yo", label: "Yorùbá" },
];
type TabKey = "tabOverview" | "tabWarnings" | "tabMap" | "tabAsk" | "tabAbout";
const TABS: { id: Tab; label: TabKey; icon: IconName; iconOn: IconName }[] = [
  { id: "overview", label: "tabOverview", icon: "home-outline", iconOn: "home" },
  { id: "warnings", label: "tabWarnings", icon: "notifications-outline", iconOn: "notifications" },
  { id: "map", label: "tabMap", icon: "map-outline", iconOn: "map" },
  { id: "ask", label: "tabAsk", icon: "chatbubbles-outline", iconOn: "chatbubbles" },
  { id: "about", label: "tabAbout", icon: "information-circle-outline", iconOn: "information-circle" },
];
const DOTS: Record<string, number> = { final: 4, medium: 3, low: 2, very_low: 1 };
// Used only if the server sends no category names (an older server); its levels then carry no category either,
// so every day shows as unavailable rather than safe.
const NAMES_EN: Record<Risk, string> = {
  none: "No expected risk", low: "Low", moderate: "Moderate", high: "High", very_high: "Very high", unavailable: "Prediction unavailable",
};
const STATUS_EN: Record<Risk, string> = {
  none: "No alert", low: "No alert", moderate: "Monitor", high: "Warning", very_high: "Severe warning", unavailable: "No prediction",
};
const DEPTH: { value: 1 | 2 | 3; label: string; hint: string; colour: keyof typeof SEVERITY; icon: IconName }[] = [
  { value: 1, label: "Puddles / ankle deep", hint: "You can still walk or drive past", colour: "yellow", icon: "water-outline" },
  { value: 2, label: "Road blocked", hint: "Knee deep or more; cars or people can't pass", colour: "amber", icon: "car-outline" },
  { value: 3, label: "Water in buildings", hint: "Water has entered homes or shops", colour: "red", icon: "home-outline" },
];
const SUGGEST: Record<Language, string[]> = {
  en: ["What is the flood risk in my area this week?", "Compare flood risk in Akoka and Yaba", "What do chance and confidence mean?",
       "Is it safe to walk through flood water?", "What should I do in a heatwave?"],
  pcm: ["Wetin be the flood risk for my area this week?", "Compare flood risk for Akoka and Yaba", "Wetin chance and confidence mean?",
        "E safe make I waka inside flood water?", "Wetin I go do when heat too much?"],
  yo: ["Kí ni ewu ìkún omi ní agbègbè mi lọ́sẹ̀ yìí?", "Ṣe àfiwé ewu ìkún omi ní Akoka àti Yaba", "Kí ni àǹfààní àti ìdánilójú túmọ̀ sí?",
       "Ṣé ó dáa láti rìn nínú omi ìkún?", "Kí ni kí n ṣe nígbà tí ooru bá pọ̀ jù?"],
};
// A busy or slow server says so in its own words; anything else is a connection problem (load test 29 Dec 2026).
const offline = (e: Error) => e instanceof BusyError || e instanceof TimeoutError ? e.message
  : `Can't reach the GROUND server (${e.message}). Check your connection, or the address under About.`;
const dayLabel = (date: string, opts: Intl.DateTimeFormatOptions) =>
  new Date(`${date}T12:00:00Z`).toLocaleDateString("en-GB", { ...opts, timeZone: "Africa/Lagos" });
const cap = (x: string) => x.charAt(0).toUpperCase() + x.slice(1);
const areaName = (c: OutlookCell) => c.area ?? `area ${c.cellId.slice(-6, -3)}`;
/** A probability as the resident reads it; never rounded down to a reassuring 0%. */
const pct = (p: number) => (p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`);
const riskName = (d: OutlookData | null, r: Risk) => d?.risk?.names?.[r] ?? NAMES_EN[r];
const riskStatus = (d: OutlookData | null, r: Risk) => d?.risk?.statuses?.[r] ?? STATUS_EN[r];
/** "Today", "Tomorrow" or the weekday, from the day's date and the current Lagos date (the old screen called the
 *  first day "Tomorrow" even once that day had begun). */
function dayName(lang: Language, date: string, style: "long" | "short" = "long") {
  const t = strings(lang), rel = relativeDay(date);
  return rel === "today" ? t.today : rel === "tomorrow" ? t.tomorrow : dayLabel(date, { weekday: style });
}
const chanceOf = (l: OutlookLevel | undefined) =>
  l && l.probability != null && riskOf(l) !== "unavailable" ? l.probability : null;

export default function App() {
  const [tab, setTab] = useState<Tab>("overview");
  const [reporting, setReporting] = useState(false);
  const [lang, setLangState] = useState<Language>("en");
  const [server, setServerState] = useState(DEFAULT_API);
  const [data, setData] = useState<OutlookData | null>(null);
  const [cell, setCell] = useState<SavedCell | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  // The outlook is shared by Overview, Warnings and Map. refreshAndNotify reads the saved server and language,
  // so it runs after they are stored.
  const load = useCallback(() => {
    setBusy(true); setErr("");
    refreshAndNotify()
      .then((r) => r && setData(r.outlook))
      .catch((e: Error) => setErr(offline(e)))
      .finally(() => setBusy(false));
  }, []);
  useEffect(() => {
    Promise.all([settings.server(), settings.lang(), settings.cell()]).then(([sv, l, c]) => {
      setServerState(sv); setLangState(l); setCell(c); load();
    });
  }, [load]);
  // Push alarms follow the language and server, so re-register after either changes.
  const setLang = (l: Language) => { setLangState(l); settings.setLang(l).then(() => { syncPush(); load(); }); };
  const setServer = (v: string) => { setServerState(v); settings.setServer(v).then(() => { syncPush(); load(); }); };
  const t = strings(lang);
  const shared = { data, cell, lang, busy, err, load };
  return (
    <SafeAreaView style={s.root}>
      <StatusBar style="light" />
      <View style={s.header}>
        <View style={s.brandRow}>
          <Image source={require("./assets/logo.png")} style={s.logo} accessibilityIgnoresInvertColors />
          <View style={{ flex: 1 }}>
            <Text style={s.title} accessibilityRole="header">GROUND</Text>
            <Text style={s.subtitle} numberOfLines={1}>{t.tagline}</Text>
            <Text style={s.place} numberOfLines={1}>{t.place(cell?.area ?? null)}</Text>
          </View>
          <LangPicker lang={lang} setLang={setLang} />
        </View>
      </View>
      <View style={s.body}>
        {reporting ? (
          <View style={{ flex: 1 }}>
            <Pressable onPress={() => setReporting(false)} style={s.backBar} accessibilityRole="button" accessibilityLabel={t.back}>
              <Icon name="arrow-back" size={20} color={C.accent} />
              <Text style={s.backText}>{t.back}</Text>
              <Text style={[s.cardTitle, { flex: 1, textAlign: "right" }]} numberOfLines={1}>{t.reportFlooding}</Text>
            </Pressable>
            <Report server={server} lang={lang} />
          </View>
        ) : (
          <>
            {tab === "overview" && <Overview {...shared} setCell={setCell} onReport={() => setReporting(true)} />}
            {tab === "warnings" && <Warnings {...shared} server={server} onReport={() => setReporting(true)} />}
            {tab === "map" && <RiskMap {...shared} />}
            {tab === "ask" && <Ask server={server} lang={lang} />}
            {tab === "about" && <About server={server} setServer={setServer} />}
          </>
        )}
      </View>
      <View style={s.tabs}>
        {TABS.map((x) => {
          const on = tab === x.id && !reporting;
          return (
            <Pressable key={x.id} onPress={() => { setTab(x.id); setReporting(false); }} style={s.tab}
                       accessibilityRole="tab" accessibilityState={{ selected: on }}>
              <View style={[s.tabPill, on && s.tabPillOn]}>
                <Icon name={on ? x.iconOn : x.icon} size={22} color={on ? C.accent : C.muted} />
              </View>
              <Text style={[s.tabText, on && s.tabTextOn]} numberOfLines={1}>{t[x.label]}</Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

interface Shared { data: OutlookData | null; cell: SavedCell | null; lang: Language; busy: boolean; err: string; load: () => void }

/** Language choice: a compact button at the top right that opens a short menu. */
function LangPicker({ lang, setLang }: { lang: Language; setLang: (l: Language) => void }) {
  const [open, setOpen] = useState(false);
  const current = LANGS.find((l) => l.code === lang) ?? LANGS[0];
  return (
    <>
      <Pressable onPress={() => setOpen(true)} style={s.langBtn} accessibilityRole="button"
                 accessibilityLabel={`Language: ${current.label}. Change language`}>
        <Icon name="globe-outline" size={16} color="#c4d0e3" />
        <Text style={s.langBtnText}>{current.label}</Text>
        <Icon name="chevron-down" size={14} color="#c4d0e3" />
      </Pressable>
      <Modal visible={open} transparent animationType="fade" onRequestClose={() => setOpen(false)}>
        <Pressable style={s.langBackdrop} onPress={() => setOpen(false)} accessibilityLabel="Close language menu">
          <View style={s.langMenu}>
            {LANGS.map((l) => {
              const on = l.code === lang;
              return (
                <Pressable key={l.code} onPress={() => { setLang(l.code); setOpen(false); }}
                           style={({ pressed }) => [s.langItem, pressed && { backgroundColor: C.line2 }]}
                           accessibilityRole="menuitem" accessibilityState={{ selected: on }}>
                  <Text style={[s.langItemText, on && s.langItemOn]}>{l.label}</Text>
                  {on && <Icon name="checkmark" size={18} color={C.accent} />}
                </Pressable>
              );
            })}
          </View>
        </Pressable>
      </Modal>
    </>
  );
}

// ---------------------------------------------------------------- shared pieces

function Dots({ n }: { n: number }) {
  return (
    <View style={{ flexDirection: "row", gap: 3 }}>
      {[1, 2, 3, 4].map((i) => <View key={i} style={[s.dot, i <= n && s.dotOn]} />)}
    </View>
  );
}

/** A category chip: colour plus the category's name, so colour is never the only signal. */
function RiskChip({ r, data, short, lang }: { r: Risk; data: OutlookData | null; short?: boolean; lang: Language }) {
  const col = RISK[r];
  const label = short && r === "none" ? strings(lang).shortNone : short && r === "unavailable" ? "–" : riskName(data, r);
  return (
    <View style={[s.chip, { backgroundColor: col.bg }]}>
      <Text style={[s.chipText, { color: col.fg }]} numberOfLines={2}>{label}</Text>
    </View>
  );
}

function StaleAndNotice({ data, lang }: { data: OutlookData | null; lang: Language }) {
  const t = strings(lang);
  return (
    <>
      {data?.stale ? <Banner kind="warn" icon="time-outline">{t.stale(lagosTime(data.issuedAt))}</Banner> : null}
      {data?.dataNotice ? <Banner kind="warn" icon="alert-circle-outline">{data.dataNotice}</Banner> : null}
    </>
  );
}

/** The CURRENT OUTLOOK message for one day. It never reassures when a hazard is Moderate or above, and a missing
 *  prediction is said to be missing, not safe. */
function summaryLines(lang: Language, data: OutlookData, row: DayRow): [string, string] {
  const t = strings(lang);
  const f = riskOf(row.flood), h = riskOf(row.heat);
  const sm = summarise(f, h);
  const of = (z: Hazard) => (z === "flood" ? f : h);
  const line = (z: Hazard) => of(z) === "unavailable" ? t.summary.otherMissing(t.hazardWord[z])
    : t.summary.other(t.hazardRisk[z], riskName(data, of(z)));
  switch (sm.kind) {
    case "unavailable": return t.summary.unavailable as [string, string];
    case "both": return t.summary.both as [string, string];
    case "calm": return t.summary.calm as [string, string];
    case "one": {
      const e = sm.elevated[0], other: Hazard = e === "flood" ? "heat" : "flood";
      const [a, b] = t.summary.one(t.hazardWord[e], line(other));
      return [cap(a), b];
    }
    case "partial": {
      const known: Hazard = sm.missing[0] === "flood" ? "heat" : "flood";
      const [a, b] = t.summary.partial(line(known), t.hazardWord[sm.missing[0]]);
      return [a, b];
    }
  }
}

function RiskCard({ hazard, l, data, lang }: { hazard: Hazard; l?: OutlookLevel; data: OutlookData; lang: Language }) {
  const t = strings(lang);
  const r = riskOf(l), col = RISK[r], p = chanceOf(l);
  const prev = l?.previousRisk && l.previousRisk !== r ? l.previousRisk : null;
  const up = prev ? riskRank(r) > riskRank(prev) : null;
  const chance = p != null ? t.chance(pct(p)) : t.noChance;
  return (
    <View style={[u.card, { padding: 0, gap: 0, overflow: "hidden" }]}
          accessibilityLabel={`${t.hazardRisk[hazard]}: ${riskName(data, r)}. ${chance}. ${t.status}: ${riskStatus(data, r)}.`}>
      <View style={[s.riskHead, { backgroundColor: col.bg }]}>
        <Icon name={hazardIcon(hazard)} size={22} color={col.fg} />
        <View style={{ flex: 1 }}>
          <Text style={[s.riskHazard, { color: col.fg }]}>{t.hazardRisk[hazard]}</Text>
          <Text style={[s.riskName, { color: col.fg }]}>{riskName(data, r)}</Text>
        </View>
        <Text style={[s.riskPct, { color: col.fg }]}>{p != null ? pct(p) : "–"}</Text>
      </View>
      <View style={{ padding: 14, gap: 7 }}>
        <Text style={s.metaStrong}>{chance}</Text>
        <Text style={s.message}>{t.desc[hazard][r]}</Text>
        <Text style={s.metaText}><Text style={{ fontWeight: "700" }}>{t.status}: </Text>{riskStatus(data, r)}</Text>
        <View style={s.actionBox}>
          <Icon name="hand-left-outline" size={16} color={C.ink2} />
          <Text style={[s.metaText, { flex: 1 }]}>{t.action[hazard][r]}</Text>
        </View>
        {l && (
          <View style={s.metaRow}>
            <Dots n={DOTS[l.confidence] ?? 1} />
            <Text style={s.small}>{t.confidence}: {t.conf[l.confidence] ?? l.confidence}</Text>
          </View>
        )}
        {prev && (
          <View style={s.metaRow}>
            <Icon name={up ? "arrow-up" : "arrow-down"} size={14} color={C.ink2} />
            <Text style={[s.small, { flex: 1 }]}>{t.changed(riskName(data, prev))}</Text>
          </View>
        )}
        {l?.operatorWarning && (
          <View style={s.metaRow}>
            <Icon name="shield-checkmark" size={14} color={C.ok} />
            <Text style={[s.small, { flex: 1 }]}>{t.operatorChecked}</Text>
          </View>
        )}
      </View>
    </View>
  );
}

/** Selectable day cards for the 14-day outlook. Scrolls sideways inside its own row, never the page. */
function DayStrip({ rows, sel, setSel, data, lang }: { rows: DayRow[]; sel: number; setSel: (i: number) => void; data: OutlookData; lang: Language }) {
  const t = strings(lang);
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingVertical: 2 }}>
      {rows.map((r, i) => {
        const on = i === sel;
        const changed = [r.flood, r.heat].some((l) => l?.previousRisk && l.previousRisk !== riskOf(l));
        const name = dayName(lang, r.day.date, "short");
        return (
          <Pressable key={r.day.date} onPress={() => setSel(i)} style={[s.dayCard, on && s.dayCardOn]}
                     accessibilityRole="button" accessibilityState={{ selected: on }}
                     accessibilityLabel={`${name} ${dayLabel(r.day.date, { day: "numeric", month: "short" })}. ` +
                       `${t.hazardRisk.flood}: ${riskName(data, riskOf(r.flood))}. ${t.hazardRisk.heat}: ${riskName(data, riskOf(r.heat))}.` +
                       (changed ? ` ${t.changed("").trim()}.` : "")}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
              <Text style={[s.dayName, on && { color: C.accent }]} numberOfLines={1}>{name}</Text>
              {changed && <Icon name="swap-vertical" size={13} color={C.ink2} />}
            </View>
            <Text style={s.dayDate}>{dayLabel(r.day.date, { day: "numeric", month: "short" })}</Text>
            {(["flood", "heat"] as const).map((h) => {
              const l = r[h], p = chanceOf(l);
              return (
                <View key={h} style={{ gap: 2 }}>
                  <View style={s.metaRow}>
                    <Icon name={hazardIcon(h)} size={12} color={C.muted} />
                    <Text style={s.dayPct}>{p != null ? pct(p) : "–"}</Text>
                  </View>
                  <RiskChip r={riskOf(l)} data={data} short lang={lang} />
                </View>
              );
            })}
            <Dots n={DOTS[r.day.confidence] ?? 1} />
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

// ---------------------------------------------------------------- overview

function Overview({ data, cell, lang, busy, err, load, setCell, onReport }: Shared & {
  setCell: (c: SavedCell) => void; onReport: () => void;
}) {
  const [msg, setMsg] = useState("");
  const [alarms, setAlarms] = useState(true);
  const [picking, setPicking] = useState(false);
  const [mode, setMode] = useState<"push" | "local" | null>(null);
  const [sel, setSel] = useState(0);
  useEffect(() => {
    settings.alarmsOn().then(setAlarms);
    syncPush().then(setMode);                          // refreshes the token, which can change
  }, []);

  const choose = async (c: SavedCell) => {
    // Ask for notifications first: browsers only allow the prompt straight after a tap.
    const allowed = alarms ? await enableAlarms() : true;
    await settings.setCell(c);
    setCell(c); setPicking(false); setSel(0);
    if (!allowed) setMsg(needsHomeScreen()
      ? "On iPhone, alarms work only from the home screen: tap Share, then Add to Home Screen, and open GROUND from there."
      : "Notifications are off for GROUND in your phone settings, so no alarms can be shown.");
    setMode(await syncPush());
    load();
  };

  const locate = async () => {
    if (!data) return;
    setMsg("Finding your area…");
    const perm = await Location.requestForegroundPermissionsAsync();
    if (!perm.granted) { setMsg("Location permission was not given. Choose your area from the list instead."); setPicking(true); return; }
    const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
    const c = nearestCell(data.cells, pos.coords.latitude, pos.coords.longitude);
    if (!c) { setMsg("You seem to be outside Yaba–Bariga, the only area GROUND covers. Choose an area from the list."); setPicking(true); return; }
    setMsg("Area found. Your location stayed on this phone.");
    await choose({ cellId: c.cellId, area: areaName(c) });
  };

  const toggleAlarms = async () => {
    const on = !alarms;
    if (on && !(await enableAlarms())) {
      setMsg(needsHomeScreen()
        ? "On iPhone, alarms work only from the home screen: tap Share, then Add to Home Screen, and open GROUND from there."
        : "Allow notifications for GROUND in your phone settings to get alarms.");
      return;
    }
    setAlarms(on); await settings.setAlarmsOn(on);
    setMode(await syncPush());
  };

  const rows = data && cell ? forCell(data, cell.cellId) : [];
  const row = rows[Math.min(sel, rows.length - 1)];
  const t = strings(lang);
  const lines = data && row ? summaryLines(lang, data, row) : null;
  const sumRisk: Risk = row ? (riskRank(riskOf(row.flood)) >= riskRank(riskOf(row.heat)) ? riskOf(row.flood) : riskOf(row.heat)) : "unavailable";
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={load} />} contentContainerStyle={s.pad}>
      {err ? <Banner kind="error">{err}</Banner> : null}
      <StaleAndNotice data={data} lang={lang} />

      <View style={s.hero}>
        <View style={s.heroTop}>
          <View style={s.heroIcon}><Icon name="location" size={20} color={C.teal} /></View>
          <View style={{ flex: 1 }}>
            <Text style={s.heroLabel}>{cell ? t.yourArea : t.welcome}</Text>
            <Text style={[s.heroArea, !cell && s.heroAreaPlain]} numberOfLines={2}>{cell ? cell.area : t.findPrompt}</Text>
          </View>
        </View>
        <Text style={s.heroMeta}>
          {data?.issuedAt ? t.updated(lagosTime(data.issuedAt)) : busy ? t.loading : t.noOutlook}
        </Text>
        <View style={s.heroBtns}>
          <View style={{ flex: 1 }}>
            <Button kind="teal" icon="navigate" label={cell ? t.locateMe : t.findMyArea} onPress={locate} disabled={!data} />
          </View>
          <View style={{ flex: 1 }}>
            <Button kind="light" icon="list" label={picking ? t.hideList : t.choose} onPress={() => setPicking(!picking)} disabled={!data} />
          </View>
        </View>
        {msg ? <Text style={s.heroMsg}>{msg}</Text> : null}
      </View>

      {picking && data && (
        <Card style={{ padding: 6, gap: 0 }}>
          {[...data.cells].sort((a, b) => (a.area ?? "~" + a.cellId).localeCompare(b.area ?? "~" + b.cellId)).map((c, i) => {
            const on = cell?.cellId === c.cellId;
            return (
              <Pressable key={c.cellId} onPress={() => choose({ cellId: c.cellId, area: areaName(c) })}
                         style={({ pressed }) => [s.listRow, i > 0 && s.listRowLine, pressed && { backgroundColor: C.line2 }]}
                         accessibilityRole="button" accessibilityState={{ selected: on }}>
                <Icon name={on ? "radio-button-on" : "radio-button-off"} size={18} color={on ? C.accent : C.muted} />
                <Text style={s.listText}>{areaName(c)}</Text>
              </Pressable>
            );
          })}
        </Card>
      )}

      {cell && data && row && lines && (
        <>
          <View style={[u.card, s.summary, { borderLeftColor: RISK[sumRisk].bg }]}>
            <Text style={s.kicker} accessibilityRole="header">{t.currentOutlook}</Text>
            <Text style={s.small}>{t.forecastFor(`${dayName(lang, row.day.date)}, ${dayLabel(row.day.date, { day: "numeric", month: "long" })}`)}</Text>
            <Text style={s.summaryTitle}>{lines[0]}</Text>
            <Text style={s.message}>{lines[1]}</Text>
            {(row.flood?.operatorWarning || row.heat?.operatorWarning) && (
              <Banner kind="warn" icon="shield-checkmark">{t.operatorInForce}</Banner>
            )}
            <Text style={s.small}>{t.notMeasured}</Text>
          </View>

          <RiskCard hazard="flood" l={row.flood} data={data} lang={lang} />
          <RiskCard hazard="heat" l={row.heat} data={data} lang={lang} />

          <SectionTitle icon="calendar-outline">{t.forecastDays}</SectionTitle>
          <Text style={s.small}>{t.tapDay}</Text>
          <DayStrip rows={rows} sel={Math.min(sel, rows.length - 1)} setSel={setSel} data={data} lang={lang} />

          <Button kind="ghost" icon="megaphone-outline" label={t.reportFlooding} onPress={onReport} />
        </>
      )}

      {cell && (
        <Card>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <View style={[s.roundIcon, { backgroundColor: alarms ? C.accentSoft : C.line2 }]}>
              <Icon name={alarms ? "notifications" : "notifications-off"} size={20} color={alarms ? C.accent : C.muted} />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={s.cardTitle} accessibilityRole="header">{t.alarms}</Text>
              <Text style={u.muted}>{alarms ? t.on : t.off}</Text>
            </View>
            <Switch value={alarms} onValueChange={toggleAlarms} trackColor={{ true: C.accent, false: "#cbd3df" }}
                    thumbColor="#fff" accessibilityLabel={t.alarms} />
          </View>
          <Text style={u.muted}>{t.alarmRule}</Text>
          {alarms && mode && (
            <Text style={s.small}>{mode === "push"
              ? "Sent by the GROUND server, even when the app is closed. The server keeps only an anonymous phone code, your area and your language."
              : Platform.OS === "web"
                ? "Alarms need notification permission" + (needsHomeScreen() ? " and, on iPhone, GROUND opened from the home screen." : ".")
                : "Raised by this phone when the outlook refreshes (opening the app, or in the background when the phone allows)."}</Text>
          )}
        </Card>
      )}

      {cell && data && rows.length > 0 && <HowToRead data={data} lang={lang} />}
      {!cell && data && <Button kind="ghost" icon="megaphone-outline" label={t.reportFlooding} onPress={onReport} />}
      {data?.notice ? <Banner kind="info">{data.notice}</Banner> : null}
    </ScrollView>
  );
}

const range = (b: Band | undefined, r: Risk) => {
  if (!b) return "–";
  const P = (x: number) => `${Math.round(x * 100)}%`;
  switch (r) {
    case "none": return `< ${P(b.low)}`;
    case "low": return `${P(b.low)}–${P(b.moderate)}`;
    case "moderate": return `${P(b.moderate)}–${P(b.high)}`;
    case "high": return `${P(b.high)}–${P(b.very_high)}`;
    case "very_high": return `≥ ${P(b.very_high)}`;
    default: return "–";
  }
};

function HowToRead({ data, lang }: { data: OutlookData; lang: Language }) {
  const t = strings(lang);
  const th = data.risk?.thresholds;
  return (
    <Card style={{ gap: 10 }}>
      <Text style={s.cardTitle} accessibilityRole="header">{t.howToRead}</Text>
      <View style={[s.legendRow, { paddingBottom: 2 }]}>
        <Text style={[s.colHead, { flex: 1.4 }]}>{t.status}</Text>
        <Text style={[s.colHead, { flex: 1 }]}>{t.bandsFlood}</Text>
        <Text style={[s.colHead, { flex: 1 }]}>{t.bandsHeat}</Text>
      </View>
      {[...RISKS, "unavailable" as Risk].map((r) => (
        <View key={r} style={s.legendRow}>
          <View style={{ flex: 1.4, gap: 2 }}>
            <RiskChip r={r} data={data} lang={lang} />
            <Text style={s.small}>{riskStatus(data, r)}</Text>
          </View>
          <Text style={[s.metaText, { flex: 1 }]}>{range(th?.flood, r)}</Text>
          <Text style={[s.metaText, { flex: 1 }]}>{range(th?.heat, r)}</Text>
        </View>
      ))}
      <Text style={s.small}>{t.readNote}</Text>
    </Card>
  );
}

// ---------------------------------------------------------------- map

/** A schematic map: one circle per area at its real centre (longitude scaled by cos(latitude)), coloured and
 *  labelled by category. No basemap or extra package; streets are not drawn. */
function RiskMap({ data, cell, lang, busy, err, load }: Shared) {
  const t = strings(lang);
  const [hazard, setHazard] = useState<Hazard>("flood");
  const [day, setDay] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [w, setW] = useState(0);
  const placed = (data?.cells ?? []).filter((c) => c.lat != null && c.lon != null);
  const skipped = (data?.cells.length ?? 0) - placed.length;
  const d = data?.days[Math.min(day, (data?.days.length ?? 1) - 1)];
  const levelOf = (id: string) => data?.levels.find((l) => l.cellId === id && l.hazard === hazard && l.date === d?.date);

  let geo: { x: (lon: number) => number; y: (lat: number) => number; h: number; size: number } | null = null;
  if (placed.length && w > 0) {
    const lats = placed.map((c) => c.lat as number), lons = placed.map((c) => c.lon as number);
    const lat0 = (Math.min(...lats) + Math.max(...lats)) / 2, k = Math.cos((lat0 * Math.PI) / 180);
    const spanX = Math.max(1e-6, (Math.max(...lons) - Math.min(...lons)) * k), spanY = Math.max(1e-6, Math.max(...lats) - Math.min(...lats));
    const ppd = Math.min((w - 48) / spanX, 420 / spanY);           // pixels per degree, height capped
    const size = Math.max(18, Math.min(44, 0.0078 * ppd));          // about 0.85 km between hexagon centres
    const pad = size / 2 + 4;
    geo = {
      x: (lon) => pad + (lon - Math.min(...lons)) * k * ppd,
      y: (lat) => pad + (Math.max(...lats) - lat) * ppd,
      h: spanY * ppd + 2 * pad, size,
    };
  }
  const pc = picked ? data?.cells.find((c) => c.cellId === picked) : null;
  const pl = pc ? levelOf(pc.cellId) : undefined;
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={load} />} contentContainerStyle={s.pad}>
      {err ? <Banner kind="error">{err}</Banner> : null}
      <StaleAndNotice data={data} lang={lang} />
      {!data ? <Empty icon="map-outline" title={busy ? t.loading : t.noOutlook} /> : (
        <>
          <View style={s.segment}>
            {(["flood", "heat"] as const).map((h) => (
              <Pressable key={h} onPress={() => setHazard(h)} style={[s.segBtn, hazard === h && s.segOn]}
                         accessibilityRole="button" accessibilityState={{ selected: hazard === h }}>
                <Icon name={hazardIcon(h)} size={16} color={hazard === h ? "#fff" : C.ink2} />
                <Text style={[s.segText, hazard === h && { color: "#fff" }]}>{t.hazardRisk[h]}</Text>
              </Pressable>
            ))}
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 6 }}>
            {data.days.map((x, i) => (
              <Pressable key={x.date} onPress={() => setDay(i)} style={[s.dayChip, i === day && s.dayChipOn]}
                         accessibilityRole="button" accessibilityState={{ selected: i === day }}>
                <Text style={[s.dayChipText, i === day && { color: "#fff" }]}>
                  {dayName(lang, x.date, "short")} {dayLabel(x.date, { day: "numeric" })}
                </Text>
              </Pressable>
            ))}
          </ScrollView>
          <Card style={{ padding: 8 }}>
            <Text style={s.cardTitle} accessibilityRole="header">{t.mapTitle} · {t.hazardRisk[hazard]}</Text>
            <View onLayout={(e) => setW(e.nativeEvent.layout.width)} style={{ width: "100%", height: geo?.h ?? 200 }}>
              {geo && placed.map((c) => {
                const l = levelOf(c.cellId), r = riskOf(l), col = RISK[r], p = chanceOf(l);
                const mine = cell?.cellId === c.cellId, on = picked === c.cellId;
                return (
                  <Pressable key={c.cellId} onPress={() => setPicked(c.cellId)}
                             accessibilityRole="button"
                             accessibilityLabel={`${cap(areaName(c))}: ${riskName(data, r)}${p != null ? `, ${pct(p)}` : ""}${mine ? `. ${t.yours}` : ""}`}
                             style={[s.mapDot, {
                               left: geo!.x(c.lon as number) - geo!.size / 2, top: geo!.y(c.lat as number) - geo!.size / 2,
                               width: geo!.size, height: geo!.size, borderRadius: geo!.size / 2, backgroundColor: col.bg,
                               borderColor: on ? C.accent : mine ? C.navy : "rgba(15,27,45,0.25)", borderWidth: on || mine ? 3 : 1,
                             }]}>
                    {geo!.size >= 26 && (
                      <Text style={[s.mapDotText, { color: col.fg }]} numberOfLines={1}>{p != null ? pct(p) : "–"}</Text>
                    )}
                  </Pressable>
                );
              })}
            </View>
          </Card>
          {pc && d && (
            <Card>
              <Text style={[s.cardTitle, { textTransform: "capitalize" }]}>{areaName(pc)}{cell?.cellId === pc.cellId ? ` · ${t.yours}` : ""}</Text>
              <Text style={s.small}>{dayName(lang, d.date)}, {dayLabel(d.date, { day: "numeric", month: "long" })}</Text>
              <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
                <RiskChip r={riskOf(pl)} data={data} lang={lang} />
                <Text style={s.metaStrong}>{chanceOf(pl) != null ? t.chance(pct(chanceOf(pl) as number)) : t.noChance}</Text>
              </View>
              <Text style={s.metaText}>{t.desc[hazard][riskOf(pl)]}</Text>
              <Text style={s.metaText}>{t.action[hazard][riskOf(pl)]}</Text>
            </Card>
          )}
          <View style={s.legendWrap}>
            {[...RISKS, "unavailable" as Risk].map((r) => <RiskChip key={r} r={r} data={data} lang={lang} />)}
          </View>
          <Text style={s.small}>{t.mapNote}</Text>
          {skipped > 0 && <Text style={s.small}>{t.noLocation(skipped)}</Text>}
        </>
      )}
    </ScrollView>
  );
}

// ---------------------------------------------------------------- warnings

/** Checked warnings first, then the automatic outlook's advisories for the saved area (Moderate or above). A day
 *  already covered by a checked warning is not listed twice. */
function Warnings({ data, cell, lang, server, onReport, load: reloadOutlook }: Shared & { server: string; onReport: () => void }) {
  const t = strings(lang);
  const [rows, setRows] = useState<PublicWarning[] | null>(null);
  const [notice, setNotice] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    setBusy(true);
    setErr("");
    api.warnings(server, lang)
      .then((r) => { setRows(r.warnings); setNotice(r.notice); })
      .catch((e: Error) => setErr(offline(e)))
      .finally(() => setBusy(false));
  }, [server, lang]);
  useEffect(load, [load]);
  const alertFrom = data?.risk?.alertFrom ?? "moderate";
  const advisories = data && cell ? forCell(data, cell.cellId).flatMap((r) => [r.flood, r.heat])
    .filter((l): l is OutlookLevel => !!l && !l.operatorWarning && riskRank(riskOf(l)) >= riskRank(alertFrom)) : [];
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={() => { load(); reloadOutlook(); }} />} contentContainerStyle={s.pad}>
      {err ? <Banner kind="error">{err}</Banner> : null}
      <StaleAndNotice data={data} lang={lang} />
      <SectionTitle icon="shield-checkmark-outline">{t.checkedWarnings}</SectionTitle>
      {rows && rows.length === 0 && <Empty icon="shield-checkmark-outline" title={t.noWarnings}>{t.noWarningsText}</Empty>}
      {rows?.map((w) => {
        const r: Risk = w.risk ?? (w.severity === "red" ? "very_high" : "high");
        const col = RISK[r];
        return (
          <View key={w.warningId} style={[u.card, { padding: 0, overflow: "hidden", gap: 0 }]}>
            <View style={[s.warnHead, { backgroundColor: col.bg }]}
                  accessibilityLabel={`${w.hazard === "flood" ? t.floodWarning : t.heatWarning}: ${riskName(data, r)}, ${riskStatus(data, r)}`}>
              <Icon name={hazardIcon(w.hazard)} size={22} color={col.fg} />
              <View style={{ flex: 1 }}>
                <Text style={[s.warnTitle, { color: col.fg }]}>{w.hazard === "flood" ? t.floodWarning : t.heatWarning}</Text>
                <Text style={[s.riskHazard, { color: col.fg }]}>{riskName(data, r)} · {riskStatus(data, r)}</Text>
              </View>
              <Icon name="shield-checkmark" size={18} color={col.fg} />
            </View>
            <View style={{ padding: 16, gap: 8 }}>
              <View style={s.metaRow}><Icon name="location-outline" size={15} color={C.muted} />
                <Text style={[s.metaText, { textTransform: "capitalize" }]}>{w.area ?? "Part of Yaba–Bariga"}</Text></View>
              <View style={s.metaRow}><Icon name="time-outline" size={15} color={C.muted} />
                <Text style={s.metaText}>{t.until(lagosTime(w.expiresAt))}</Text></View>
              <View style={s.metaRow}><Icon name="stats-chart-outline" size={15} color={C.muted} />
                <Text style={s.metaText}>{w.probability != null ? t.chance(pct(w.probability)) : t.noChance}</Text></View>
              <Text style={s.message}>{w.message ?? t.wordingPending}</Text>
              <View style={s.actionBox}>
                <Icon name="hand-left-outline" size={16} color={C.ink2} />
                <Text style={[s.metaText, { flex: 1 }]}>{t.action[w.hazard][r]}</Text>
              </View>
              <Text style={s.small}>{t.updatedAt(lagosTime(w.updatedAt ?? w.issuedAt))}</Text>
            </View>
          </View>
        );
      })}

      <SectionTitle icon="calendar-outline">{t.advisories}</SectionTitle>
      {!cell ? <Text style={u.muted}>{t.chooseForAdvisories}</Text>
        : advisories.length === 0 ? (
          <Card><Text style={u.muted}>{data ? t.noAdvisories(cell.area) : t.loading}</Text></Card>
        ) : advisories.map((l) => {
          const r = riskOf(l), col = RISK[r], p = chanceOf(l);
          return (
            <View key={`${l.hazard}|${l.date}`} style={[u.card, { padding: 0, overflow: "hidden", gap: 0 }]}>
              <View style={[s.warnHead, { backgroundColor: col.bg }]}>
                <Icon name={hazardIcon(l.hazard)} size={22} color={col.fg} />
                <View style={{ flex: 1 }}>
                  <Text style={[s.warnTitle, { color: col.fg }]}>{t.hazardRisk[l.hazard]}: {riskName(data, r)}</Text>
                  <Text style={[s.riskHazard, { color: col.fg }]}>{riskStatus(data, r)}</Text>
                </View>
              </View>
              <View style={{ padding: 16, gap: 8 }}>
                <View style={s.metaRow}><Icon name="location-outline" size={15} color={C.muted} />
                  <Text style={[s.metaText, { textTransform: "capitalize" }]}>{cell.area}</Text></View>
                <View style={s.metaRow}><Icon name="calendar-outline" size={15} color={C.muted} />
                  <Text style={s.metaText}>{dayName(lang, l.date)}, {dayLabel(l.date, { day: "numeric", month: "long" })} · 1 pm–1 pm</Text></View>
                <View style={s.metaRow}><Icon name="stats-chart-outline" size={15} color={C.muted} />
                  <Text style={s.metaText}>{p != null ? t.chance(pct(p)) : t.noChance} · {t.conf[l.confidence] ?? l.confidence}</Text></View>
                <Text style={s.message}>{t.desc[l.hazard][r]}</Text>
                <View style={s.actionBox}>
                  <Icon name="hand-left-outline" size={16} color={C.ink2} />
                  <Text style={[s.metaText, { flex: 1 }]}>{t.action[l.hazard][r]}</Text>
                </View>
                <Text style={s.small}>{t.fromOutlook(lagosTime(data?.issuedAt ?? null))}</Text>
              </View>
            </View>
          );
        })}
      <Button kind="ghost" icon="megaphone-outline" label={t.reportFlooding} onPress={onReport} />
      {notice ? <Banner kind="info">{notice}</Banner> : null}
    </ScrollView>
  );
}

// ---------------------------------------------------------------- report

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <Card style={{ gap: 12 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
        <View style={s.stepNum}><Text style={s.stepNumText}>{n}</Text></View>
        <Text style={s.cardTitle} accessibilityRole="header">{title}</Text>
      </View>
      {children}
    </Card>
  );
}

function Report({ server, lang }: { server: string; lang: Language }) {
  const t = strings(lang);
  const [coords, setCoords] = useState<{ lat: number; lon: number } | null>(null);
  const [locMsg, setLocMsg] = useState("");
  const [severity, setSeverity] = useState<1 | 2 | 3 | null>(null);
  const [place, setPlace] = useState("");
  const [desc, setDesc] = useState("");
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const locate = async () => {
    setLocMsg("Finding your location…");
    const perm = await Location.requestForegroundPermissionsAsync();
    if (!perm.granted) { setLocMsg("Location permission was not given. You can still describe the place below."); return; }
    const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
    setCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude });
    setLocMsg("Location found (stored rounded to about 100 m).");
  };

  const send = () => {
    if (!coords || !severity) return;
    setBusy(true);
    setResult(null);
    api.report(server, { lat: coords.lat, lon: coords.lon, severity, placeText: place, description: desc,
                         observedAt: new Date().toISOString() })
      .then((r) => { setResult({ ok: true, text: r.message }); setSeverity(null); setPlace(""); setDesc(""); })
      .catch((e: Error) => setResult({ ok: false, text: e.message }))
      .finally(() => setBusy(false));
  };

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Banner kind="danger">This does not call emergency services. In an emergency call 112 or 767.</Banner>
      <Step n={1} title={t.whereFlood}>
        <Button kind={coords ? "ghost" : "primary"} icon={coords ? "checkmark-circle" : "navigate"}
                label={coords ? "Location found · update" : "Use my location"} onPress={locate} />
        {locMsg ? <Text style={u.muted}>{locMsg}</Text> : null}
        <TextInput style={s.input} placeholder="Street or landmark (e.g. Herbert Macaulay Way by Yaba bus stop)"
                   placeholderTextColor="#98a2b3" value={place} onChangeText={setPlace} maxLength={120} />
      </Step>
      <Step n={2} title={t.howBad}>
        {DEPTH.map((d) => {
          const on = severity === d.value;
          const col = SEVERITY[d.colour];
          return (
            <Pressable key={d.value} onPress={() => setSeverity(d.value)}
                       style={[s.option, on && { borderColor: col.bg, backgroundColor: "#fffdf7" }]}
                       accessibilityRole="radio" accessibilityState={{ checked: on }}>
              <View style={[s.roundIcon, { backgroundColor: col.bg }]}><Icon name={d.icon} size={20} color={col.fg} /></View>
              <View style={{ flex: 1 }}>
                <Text style={s.cardTitle}>{d.label}</Text>
                <Text style={u.muted}>{d.hint}</Text>
              </View>
              <Icon name={on ? "checkmark-circle" : "ellipse-outline"} size={24} color={on ? C.accent : "#c3cad6"} />
            </Pressable>
          );
        })}
      </Step>
      <Step n={3} title={t.anythingElse}>
        <TextInput style={[s.input, { height: 90 }]} multiline maxLength={500} value={desc} onChangeText={setDesc}
                   placeholderTextColor="#98a2b3" placeholder="What you see. Please don't include names or phone numbers." />
      </Step>
      <Button icon="send" label={t.sendReport} onPress={send} disabled={!coords || !severity} busy={busy} />
      {!coords && <Text style={[u.muted, { textAlign: "center" }]}>Your location is needed to send a report.</Text>}
      {result ? <Banner kind={result.ok ? "ok" : "error"}>{result.text}</Banner> : null}
    </ScrollView>
  );
}

// ---------------------------------------------------------------- ask

interface Turn { id: number; q: string; a?: AdvisorAnswer; err?: string }

/** Chat with the advisor (D-031, D-042). Outlook answers come from the stored outlook; the area an answer was
 *  about is sent with the next question so follow-ups ("and the heat?") need no area. */
function Ask({ server, lang }: { server: string; lang: Language }) {
  const [q, setQ] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [area, setArea] = useState<string | undefined>();
  const [saved, setSaved] = useState<SavedCell | null>(null);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  useEffect(() => { settings.cell().then(setSaved); }, []);
  const ask = (text = q) => {
    const t = text.trim();
    if (!t || busy) return;
    const id = Date.now();
    setBusy(true); setQ("");
    setTurns((xs) => [...xs, { id, q: t }]);
    api.ask(server, t, lang, { cellId: saved?.cellId, area })
      .then((a) => {
        if (a.area) setArea(a.area);
        setTurns((xs) => xs.map((x) => (x.id === id ? { ...x, a } : x)));
      })
      .catch((e: Error) => setTurns((xs) => xs.map((x) => (x.id === id ? { ...x, err: e.message } : x))))
      .finally(() => setBusy(false));
  };
  const reset = () => { setTurns([]); setArea(undefined); };
  return (
    <View style={{ flex: 1 }}>
      <ScrollView ref={scroll} contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled"
                  onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}>
        {turns.length === 0 ? (
          <Card style={{ alignItems: "center", paddingVertical: 24 }}>
            <View style={u.emptyIcon}><Icon name="chatbubbles" size={26} color={C.accent} /></View>
            <Text style={u.emptyTitle}>Ask GROUND</Text>
            <Text style={[u.muted, { textAlign: "center" }]}>
              About your area's flood and heat outlook, staying safe in floods or heat, or a GROUND warning.
            </Text>
            <View style={s.suggest}>
              {SUGGEST[lang].map((x) => (
                <Pressable key={x} onPress={() => ask(x)} style={({ pressed }) => [s.suggestChip, pressed && u.pressed]} accessibilityRole="button">
                  <Text style={s.suggestText}>{x}</Text>
                </Pressable>
              ))}
            </View>
          </Card>
        ) : (
          <View style={s.chatTop}>
            <Text style={[s.small, { flex: 1 }]}>{area ? `Talking about: ${area}` : saved ? `Your area: ${saved.area}` : ""}</Text>
            <Pressable onPress={reset} style={s.newChat} accessibilityRole="button" accessibilityLabel="New chat">
              <Icon name="refresh" size={15} color={C.accent} />
              <Text style={s.newChatText}>New chat</Text>
            </Pressable>
          </View>
        )}
        {turns.map((t) => (
          <View key={t.id} style={{ gap: 10 }}>
            <View style={s.bubbleMe}><Text style={s.bubbleMeText}>{t.q}</Text></View>
            {t.err ? <Banner kind="error">{t.err}</Banner> : !t.a ? (
              <View style={s.bubbleBot}><ActivityIndicator color={C.accent} /></View>
            ) : (
              <View style={s.bubbleBot}>
                <Text style={s.message}>{t.a.answer}</Text>
                {t.a.sources.length > 0 && (
                  <View style={s.metaRow}>
                    <Icon name={t.a.engine === "outlook" ? "calendar-outline" : "book-outline"} size={14} color={C.muted} />
                    <Text style={[s.small, { flex: 1 }]}>{t.a.sources.map((x) => x.title).join(" · ")}</Text>
                  </View>
                )}
                <Text style={s.small}>{t.a.notice}</Text>
              </View>
            )}
          </View>
        ))}
      </ScrollView>
      <View style={s.composer}>
        <TextInput style={s.composerInput} multiline maxLength={500} value={q} onChangeText={setQ}
                   placeholderTextColor="#98a2b3" placeholder={strings(lang).typeQuestion} onSubmitEditing={() => ask()} />
        <Pressable onPress={() => ask()} disabled={busy || !q.trim()} accessibilityRole="button" accessibilityLabel="Ask"
                   style={[s.send, (busy || !q.trim()) && { opacity: 0.4 }]}>
          <Icon name="arrow-up" size={22} color="#fff" />
        </Pressable>
      </View>
    </View>
  );
}

// ---------------------------------------------------------------- about

function About({ server, setServer }: { server: string; setServer: (v: string) => void }) {
  const [draft, setDraft] = useState(server);
  const [saved, setSaved] = useState(false);
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Card>
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
          <Image source={require("./assets/logo.png")} style={{ width: 44, height: 44 }} />
          <View style={{ flex: 1 }}>
            <Text style={s.cardTitle} accessibilityRole="header">About GROUND</Text>
            <Text style={s.small}>Redeemer's University · research project</Text>
          </View>
        </View>
        <Text style={s.message}>
          GROUND estimates flood and heat risk up to two weeks ahead for small areas of Yaba and Bariga, Lagos. It is
          experimental and is not an official warning service: follow LASEMA, NEMA and NiMet.
        </Text>
        <Text style={u.muted}>
          The Outlook is automatic and nobody checks it. The Warnings tab shows only warnings a trained operator has checked
          and activated. Days further ahead are less certain, and levels can go up or down as forecasts change.
        </Text>
      </Card>
      <Card>
        <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
          <Icon name="lock-closed" size={18} color={C.ok} />
          <Text style={s.cardTitle} accessibilityRole="header">Privacy</Text>
        </View>
        <Text style={u.muted}>
          No account, name or phone number is asked for. To find your area the app uses your location on this phone only:
          it downloads the outlook for every area and picks yours, so your position is never sent. If you turn alarms on,
          the server keeps an anonymous code for this phone, the area you chose (about 0.7 km²) and your language, so it
          can send alarms; turning alarms off deletes them. A report stores your position rounded to about 100 m, the time,
          how deep the water is and what you write. Reviewers read reports to check the research model.
        </Text>
      </Card>
      <Card>
        <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
          <Icon name="server-outline" size={18} color={C.ink2} />
          <Text style={s.cardTitle} accessibilityRole="header">Server (testers)</Text>
        </View>
        <TextInput style={s.input} value={draft} onChangeText={(v) => { setDraft(v); setSaved(false); }} autoCapitalize="none"
                   autoCorrect={false} placeholder="https://…/api" placeholderTextColor="#98a2b3" />
        <Button kind="ghost" icon={saved ? "checkmark" : "save-outline"} label={saved ? "Saved" : "Save address"}
                onPress={() => { setServer(draft.trim()); setSaved(true); }} />
        <Text style={s.small}>Current: {server}</Text>
      </Card>
    </ScrollView>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: C.bg },
  header: { backgroundColor: C.navy, paddingTop: Platform.OS === "android" ? 40 : 14, paddingBottom: 14, paddingHorizontal: 16, gap: 12 },
  brandRow: { flexDirection: "row", alignItems: "center", gap: 10 },
  logo: { width: 34, height: 34 },
  title: { color: "#fff", fontSize: 18, fontWeight: "800", letterSpacing: 2.5 },
  subtitle: { color: "#8fa3c0", fontSize: 12.5, marginTop: 1 },
  langBtn: { flexDirection: "row", alignItems: "center", gap: 5, paddingVertical: 7, paddingHorizontal: 10, borderRadius: 10,
             backgroundColor: "rgba(255,255,255,0.08)", borderWidth: 1, borderColor: "rgba(255,255,255,0.14)" },
  langBtnText: { color: "#fff", fontSize: 13.5, fontWeight: "600" },
  langBackdrop: { flex: 1, backgroundColor: "rgba(0,0,0,0.25)", alignItems: "flex-end",
                  paddingTop: Platform.OS === "android" ? 92 : 66, paddingRight: 16 },
  langMenu: { backgroundColor: "#fff", borderRadius: 12, paddingVertical: 6, minWidth: 170, boxShadow: "0 10px 30px rgba(15,27,45,0.25)" },
  langItem: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12, paddingVertical: 12, paddingHorizontal: 16 },
  langItemText: { color: C.ink, fontSize: 15 },
  langItemOn: { color: C.accent, fontWeight: "700" },
  body: { flex: 1 },
  pad: { padding: 16, gap: 12, paddingBottom: 28 },

  hero: { backgroundColor: C.navy2, borderRadius: 20, padding: 18, gap: 12, boxShadow: "0 10px 30px rgba(15,27,45,0.25)" },
  heroTop: { flexDirection: "row", gap: 12, alignItems: "center" },
  heroIcon: { width: 40, height: 40, borderRadius: 12, backgroundColor: "rgba(60,200,189,0.15)", alignItems: "center", justifyContent: "center" },
  heroLabel: { color: "#8fa3c0", fontSize: 12.5, fontWeight: "700", textTransform: "uppercase", letterSpacing: 0.8 },
  heroArea: { color: "#fff", fontSize: 21, fontWeight: "800", textTransform: "capitalize" },
  heroAreaPlain: { textTransform: "none", fontSize: 19 },
  heroMeta: { color: "#a9b8cf", fontSize: 13.5 },
  heroBtns: { flexDirection: "row", gap: 10 },
  heroMsg: { color: "#dfe8f6", fontSize: 13.5, backgroundColor: "rgba(255,255,255,0.08)", padding: 10, borderRadius: 10 },

  tiles: { flexDirection: "row", gap: 12 },
  tile: { flex: 1, borderRadius: 18, padding: 16, gap: 4, minHeight: 112, boxShadow: "0 4px 14px rgba(15,27,45,0.08)" },
  tileHazard: { fontSize: 13, fontWeight: "700", textTransform: "uppercase", letterSpacing: 0.6, opacity: 0.85, marginTop: 6 },
  tileLevel: { fontSize: 24, fontWeight: "800" },
  pill: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 3, borderRadius: 10, paddingVertical: 7, paddingHorizontal: 6, minHeight: 34 },
  pillText: { fontSize: 13.5, fontWeight: "700", flexShrink: 1 },

  dayRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 10 },
  dayLine: { borderTopWidth: 1, borderTopColor: C.line2, paddingVertical: 9 },
  colHead: { fontSize: 12, fontWeight: "700", color: C.muted, textTransform: "uppercase", letterSpacing: 0.5 },
  colHeadBox: { flex: 1, flexDirection: "row", alignItems: "center", gap: 4 },
  date: { width: 42, alignItems: "center", backgroundColor: C.line2, borderRadius: 10, paddingVertical: 4 },
  dateDow: { fontSize: 11, fontWeight: "700", color: C.muted, textTransform: "uppercase" },
  dateNum: { fontSize: 17, fontWeight: "800", color: C.ink },
  confText: { fontSize: 11.5, color: C.muted },
  dot: { width: 6, height: 6, borderRadius: 3, backgroundColor: "#d5dbe5" },
  dotOn: { backgroundColor: C.accent },

  cardTitle: { fontSize: 16, fontWeight: "700", color: C.ink },
  message: { fontSize: 16, lineHeight: 23, color: C.ink },
  small: { fontSize: 12.5, color: C.muted, lineHeight: 18 },
  roundIcon: { width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center" },
  legend: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  legendChip: { borderRadius: 8, paddingVertical: 4, paddingHorizontal: 10 },
  legendText: { fontSize: 13, fontWeight: "700" },

  listRow: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 13, paddingHorizontal: 12, minHeight: 48, borderRadius: 10 },
  listRowLine: { borderTopWidth: 1, borderTopColor: C.line2 },
  listText: { fontSize: 16, color: C.ink, textTransform: "capitalize" },

  warnHead: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 14, paddingHorizontal: 16 },
  warnTitle: { flex: 1, fontSize: 18, fontWeight: "800" },
  metaRow: { flexDirection: "row", alignItems: "center", gap: 6 },
  metaText: { fontSize: 14, color: C.ink2 },

  stepNum: { width: 28, height: 28, borderRadius: 14, backgroundColor: C.navy, alignItems: "center", justifyContent: "center" },
  stepNumText: { color: "#fff", fontWeight: "800" },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: C.line, borderRadius: 12, padding: 13, fontSize: 16, color: C.ink, textAlignVertical: "top" },
  option: { flexDirection: "row", alignItems: "center", gap: 12, backgroundColor: "#fff", borderWidth: 2, borderColor: C.line, borderRadius: 14, padding: 12, minHeight: 64 },

  suggest: { gap: 8, alignSelf: "stretch", marginTop: 8 },
  suggestChip: { borderWidth: 1, borderColor: C.line, backgroundColor: C.bg, borderRadius: 12, paddingVertical: 11, paddingHorizontal: 14 },
  suggestText: { color: C.ink2, fontSize: 15 },
  bubbleMe: { alignSelf: "flex-end", maxWidth: "85%", backgroundColor: C.accent, borderRadius: 18, borderBottomRightRadius: 6, paddingVertical: 10, paddingHorizontal: 14 },
  bubbleMeText: { color: "#fff", fontSize: 16, lineHeight: 22 },
  bubbleBot: { alignSelf: "flex-start", maxWidth: "92%", backgroundColor: "#fff", borderRadius: 18, borderBottomLeftRadius: 6, padding: 14, gap: 8, borderWidth: 1, borderColor: C.line },
  chatTop: { flexDirection: "row", alignItems: "center", gap: 8 },
  newChat: { flexDirection: "row", alignItems: "center", gap: 5, paddingVertical: 6, paddingHorizontal: 10, borderRadius: 10, backgroundColor: C.accentSoft },
  newChatText: { color: C.accent, fontSize: 13, fontWeight: "600" },
  composer: { flexDirection: "row", alignItems: "flex-end", gap: 8, padding: 10, backgroundColor: "#fff", borderTopWidth: 1, borderTopColor: C.line },
  composerInput: { flex: 1, maxHeight: 110, minHeight: 44, backgroundColor: C.bg, borderRadius: 22, paddingHorizontal: 16, paddingVertical: 11, fontSize: 16, color: C.ink },
  send: { width: 44, height: 44, borderRadius: 22, backgroundColor: C.accent, alignItems: "center", justifyContent: "center" },

  place: { color: "#c4d0e3", fontSize: 12.5, marginTop: 1, textTransform: "capitalize" },
  backBar: { flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: 16, paddingVertical: 12, minHeight: 48,
             backgroundColor: "#fff", borderBottomWidth: 1, borderBottomColor: C.line },
  backText: { color: C.accent, fontSize: 15, fontWeight: "700" },
  chip: { borderRadius: 8, paddingVertical: 4, paddingHorizontal: 8, alignSelf: "flex-start", maxWidth: "100%" },
  chipText: { fontSize: 12.5, fontWeight: "700" },
  summary: { borderLeftWidth: 6, gap: 6 },
  kicker: { fontSize: 12.5, fontWeight: "800", color: C.ink2, letterSpacing: 1, textTransform: "uppercase" },
  summaryTitle: { fontSize: 20, fontWeight: "800", color: C.ink, lineHeight: 26 },
  riskHead: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 12, paddingHorizontal: 14 },
  riskHazard: { fontSize: 12.5, fontWeight: "700", textTransform: "uppercase", letterSpacing: 0.5, opacity: 0.9 },
  riskName: { fontSize: 21, fontWeight: "800", flexShrink: 1 },
  riskPct: { fontSize: 20, fontWeight: "800" },
  metaStrong: { fontSize: 15, fontWeight: "700", color: C.ink },
  actionBox: { flexDirection: "row", gap: 8, alignItems: "flex-start", backgroundColor: C.bg, borderRadius: 10, padding: 10 },
  dayCard: { width: 108, backgroundColor: "#fff", borderRadius: 14, borderWidth: 1, borderColor: C.line, padding: 9, gap: 6 },
  dayCardOn: { borderColor: C.accent, borderWidth: 2, backgroundColor: "#f7faff" },
  dayName: { fontSize: 13.5, fontWeight: "800", color: C.ink, flexShrink: 1 },
  dayDate: { fontSize: 12, color: C.muted, marginTop: -4 },
  dayPct: { fontSize: 12.5, fontWeight: "700", color: C.ink2 },
  legendRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  legendWrap: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  segment: { flexDirection: "row", gap: 8 },
  segBtn: { flex: 1, flexDirection: "row", gap: 6, alignItems: "center", justifyContent: "center", minHeight: 44, borderRadius: 12,
            borderWidth: 1, borderColor: C.line, backgroundColor: "#fff", paddingHorizontal: 8 },
  segOn: { backgroundColor: C.navy, borderColor: C.navy },
  segText: { fontSize: 14, fontWeight: "700", color: C.ink2, flexShrink: 1 },
  dayChip: { paddingVertical: 8, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: C.line, backgroundColor: "#fff", minHeight: 40, justifyContent: "center" },
  dayChipOn: { backgroundColor: C.accent, borderColor: C.accent },
  dayChipText: { fontSize: 13, fontWeight: "700", color: C.ink2 },
  mapDot: { position: "absolute", alignItems: "center", justifyContent: "center" },
  mapDotText: { fontSize: 10, fontWeight: "800" },

  tabs: { flexDirection: "row", backgroundColor: "#fff", borderTopWidth: 1, borderTopColor: C.line, paddingTop: 6, paddingBottom: Platform.OS === "ios" ? 0 : 6 },
  tab: { flex: 1, alignItems: "center", gap: 2, minHeight: 52 },
  tabPill: { paddingHorizontal: 16, paddingVertical: 3, borderRadius: 14 },
  tabPillOn: { backgroundColor: C.accentSoft },
  tabText: { color: C.muted, fontSize: 11.5, fontWeight: "600" },
  tabTextOn: { color: C.accent, fontWeight: "800" },
});
