import { StatusBar } from "expo-status-bar";
import * as Location from "expo-location";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ComponentRef, ReactNode } from "react";
import {
  ActivityIndicator, Image, Modal, Platform, Pressable, RefreshControl, SafeAreaView, ScrollView, StyleSheet, Switch, Text, TextInput, View,
} from "react-native";
import { enableAlarms, refreshAndNotify, SavedCell, settings, syncPush } from "./src/alerts";
import { AdvisorAnswer, api, DEFAULT_API, Language, lagosTime, PublicWarning } from "./src/api";
import { needsHomeScreen } from "./src/webpush";
import { strings } from "./src/strings";
import { forCell, hazardName, Hazard, levelName, nearestCell, Outlook as OutlookData, OutlookLevel, rank } from "./src/outlook";
import { Banner, Button, C, Card, Empty, hazardIcon, Icon, IconName, LEVEL, SectionTitle, SEVERITY, u } from "./src/ui";

type Tab = "outlook" | "warnings" | "report" | "ask" | "about";

const LANGS: { code: Language; label: string }[] = [
  { code: "en", label: "English" }, { code: "pcm", label: "Pidgin" }, { code: "yo", label: "Yorùbá" },
];
const TABS: { id: Tab; label: "tabOutlook" | "tabWarnings" | "tabReport" | "tabAsk" | "tabAbout"; icon: IconName; iconOn: IconName }[] = [
  { id: "outlook", label: "tabOutlook", icon: "calendar-outline", iconOn: "calendar" },
  { id: "warnings", label: "tabWarnings", icon: "notifications-outline", iconOn: "notifications" },
  { id: "report", label: "tabReport", icon: "megaphone-outline", iconOn: "megaphone" },
  { id: "ask", label: "tabAsk", icon: "chatbubbles-outline", iconOn: "chatbubbles" },
  { id: "about", label: "tabAbout", icon: "information-circle-outline", iconOn: "information-circle" },
];
const CONFIDENCE: Record<string, { text: string; dots: number }> = {
  final: { text: "Final", dots: 4 }, medium: { text: "Likely", dots: 3 },
  low: { text: "May change", dots: 2 }, very_low: { text: "Early guide", dots: 1 },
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
const offline = (e: Error) => `Can't reach the GROUND server (${e.message}). Check your connection, or the address under About.`;
const dayLabel = (iso: string, opts: Intl.DateTimeFormatOptions) =>
  new Date(iso).toLocaleDateString("en-GB", { ...opts, timeZone: "Africa/Lagos" });

export default function App() {
  const [tab, setTab] = useState<Tab>("outlook");
  const [lang, setLangState] = useState<Language>("en");
  const [server, setServerState] = useState(DEFAULT_API);
  useEffect(() => {                                    // the background refresh reads the same saved settings
    settings.server().then(setServerState);
    settings.lang().then(setLangState);
  }, []);
  // Push alarms follow the language and server, so re-register after either changes.
  const setLang = (l: Language) => { setLangState(l); settings.setLang(l).then(syncPush); };
  const setServer = (v: string) => { setServerState(v); settings.setServer(v).then(syncPush); };
  return (
    <SafeAreaView style={s.root}>
      <StatusBar style="light" />
      <View style={s.header}>
        <View style={s.brandRow}>
          <Image source={require("./assets/logo.png")} style={s.logo} accessibilityIgnoresInvertColors />
          <View style={{ flex: 1 }}>
            <Text style={s.title}>GROUND</Text>
            <Text style={s.subtitle}>{strings(lang).subtitle}</Text>
          </View>
          <LangPicker lang={lang} setLang={setLang} />
        </View>
      </View>
      <View style={s.body}>
        {tab === "outlook" && <Outlook server={server} lang={lang} />}
        {tab === "warnings" && <Warnings server={server} lang={lang} />}
        {tab === "report" && <Report server={server} lang={lang} />}
        {tab === "ask" && <Ask server={server} lang={lang} />}
        {tab === "about" && <About server={server} setServer={setServer} />}
      </View>
      <View style={s.tabs}>
        {TABS.map((t) => {
          const on = tab === t.id;
          return (
            <Pressable key={t.id} onPress={() => setTab(t.id)} style={s.tab} accessibilityRole="tab" accessibilityState={{ selected: on }}>
              <View style={[s.tabPill, on && s.tabPillOn]}>
                <Icon name={on ? t.iconOn : t.icon} size={22} color={on ? C.accent : C.muted} />
              </View>
              <Text style={[s.tabText, on && s.tabTextOn]} numberOfLines={1}>{strings(lang)[t.label]}</Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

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

// ---------------------------------------------------------------- outlook

function Pill({ l, lang, hazard, big }: { l?: OutlookLevel; lang: Language; hazard: Hazard; big?: boolean }) {
  const lv = l?.level ?? "unknown";
  const col = LEVEL[lv];
  const up = l?.previous && l.previous !== l.level ? rank(l.level) > rank(l.previous) : null;
  const label = l ? levelName(lang, l.level) : "–";
  return (
    <View style={[big ? s.tile : s.pill, { backgroundColor: col.bg }]}
          accessibilityLabel={`${hazardName(lang, hazard)} ${label}${up == null ? "" : up ? ", up" : ", down"}${l?.operatorWarning ? ", checked by an operator" : ""}`}>
      {big && <Icon name={hazardIcon(hazard)} size={22} color={col.fg} />}
      {big && <Text style={[s.tileHazard, { color: col.fg }]}>{hazardName(lang, hazard)}</Text>}
      <Text style={[big ? s.tileLevel : s.pillText, { color: col.fg }]} numberOfLines={1}>{label}</Text>
      {up != null && <Icon name={up ? "arrow-up" : "arrow-down"} size={big ? 18 : 13} color={col.fg} />}
      {l?.operatorWarning && <Icon name="shield-checkmark" size={big ? 18 : 13} color={col.fg} />}
    </View>
  );
}

function Dots({ n }: { n: number }) {
  return (
    <View style={{ flexDirection: "row", gap: 3 }}>
      {[1, 2, 3, 4].map((i) => <View key={i} style={[s.dot, i <= n && s.dotOn]} />)}
    </View>
  );
}

function Outlook({ server, lang }: { server: string; lang: Language }) {
  const [data, setData] = useState<OutlookData | null>(null);
  const [cell, setCell] = useState<SavedCell | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [alarms, setAlarms] = useState(true);
  const [picking, setPicking] = useState(false);
  const [mode, setMode] = useState<"push" | "local" | null>(null);

  const load = useCallback(() => {
    setBusy(true); setErr("");
    refreshAndNotify()
      .then((r) => r && setData(r.outlook))
      .catch((e: Error) => setErr(offline(e)))
      .finally(() => setBusy(false));
  }, []);
  useEffect(() => {
    settings.cell().then(setCell);
    settings.alarmsOn().then(setAlarms);
    syncPush().then(setMode);                          // refreshes the token, which can change
  }, []);
  useEffect(load, [load, server, lang]);

  const choose = async (c: SavedCell) => {
    // Ask for notifications first: browsers only allow the prompt straight after a tap.
    const allowed = alarms ? await enableAlarms() : true;
    await settings.setCell(c);
    setCell(c); setPicking(false);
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
    await choose({ cellId: c.cellId, area: c.area ?? `area ${c.cellId.slice(-6, -3)}` });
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
  const first = rows[0];
  const t = strings(lang);
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={load} />} contentContainerStyle={s.pad}>
      {err ? <Banner kind="error">{err}</Banner> : null}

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
            const area = c.area ?? `Area ${c.cellId.slice(-6, -3)}`;
            const on = cell?.cellId === c.cellId;
            return (
              <Pressable key={c.cellId} onPress={() => choose({ cellId: c.cellId, area: c.area ?? `area ${c.cellId.slice(-6, -3)}` })}
                         style={({ pressed }) => [s.listRow, i > 0 && s.listRowLine, pressed && { backgroundColor: C.line2 }]}
                         accessibilityRole="button" accessibilityState={{ selected: on }}>
                <Icon name={on ? "radio-button-on" : "radio-button-off"} size={18} color={on ? C.accent : C.muted} />
                <Text style={s.listText}>{area}</Text>
              </Pressable>
            );
          })}
        </Card>
      )}

      {cell && first && (
        <>
          <SectionTitle icon="moon-outline">
            {first.day.confidence === "final" ? t.tomorrow : t.nextDay} · {dayLabel(first.day.windowStart, { weekday: "long", day: "numeric", month: "short" })}
          </SectionTitle>
          <View style={s.tiles}>
            <Pill big l={first.flood} lang={lang} hazard="flood" />
            <Pill big l={first.heat} lang={lang} hazard="heat" />
          </View>
        </>
      )}

      {cell && rows.length > 1 && (
        <>
          <SectionTitle icon="calendar-outline">{t.nextTwoWeeks}</SectionTitle>
          <Card style={{ paddingVertical: 6, gap: 0 }}>
            <View style={[s.dayRow, { paddingVertical: 8 }]}>
              <Text style={[s.colHead, { flex: 1.25 }]}>{t.day}</Text>
              <View style={s.colHeadBox}><Icon name="water" size={13} color={C.muted} /><Text style={s.colHead}>{hazardName(lang, "flood")}</Text></View>
              <View style={s.colHeadBox}><Icon name="sunny" size={13} color={C.muted} /><Text style={s.colHead}>{hazardName(lang, "heat")}</Text></View>
            </View>
            {rows.slice(1).map((r) => {
              const conf = CONFIDENCE[r.day.confidence] ?? { text: r.day.confidence, dots: 1 };
              return (
                <View key={r.day.date} style={[s.dayRow, s.dayLine]}>
                  <View style={{ flex: 1.25, flexDirection: "row", gap: 10, alignItems: "center" }}>
                    <View style={s.date}>
                      <Text style={s.dateDow}>{dayLabel(r.day.windowStart, { weekday: "short" })}</Text>
                      <Text style={s.dateNum}>{dayLabel(r.day.windowStart, { day: "numeric" })}</Text>
                    </View>
                    <View style={{ gap: 4 }}>
                      <Dots n={conf.dots} />
                      <Text style={s.confText}>{conf.text}</Text>
                    </View>
                  </View>
                  <View style={{ flex: 1 }}><Pill l={r.flood} lang={lang} hazard="flood" /></View>
                  <View style={{ flex: 1 }}><Pill l={r.heat} lang={lang} hazard="heat" /></View>
                </View>
              );
            })}
          </Card>
        </>
      )}

      {cell && (
        <Card>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <View style={[s.roundIcon, { backgroundColor: alarms ? C.accentSoft : C.line2 }]}>
              <Icon name={alarms ? "notifications" : "notifications-off"} size={20} color={alarms ? C.accent : C.muted} />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={s.cardTitle} accessibilityRole="header">Alarms</Text>
              <Text style={u.muted}>{alarms ? "On" : "Off"}</Text>
            </View>
            <Switch value={alarms} onValueChange={toggleAlarms} trackColor={{ true: C.accent, false: "#cbd3df" }}
                    thumbColor="#fff" accessibilityLabel="Alarms" />
          </View>
          <Text style={u.muted}>The evening before a day at Yellow or above, and when a day in the next two weeks rises to
            Yellow or above or comes back down.</Text>
          {alarms && mode && (
            <Text style={s.small}>{mode === "push"
              ? "Sent by the GROUND server, even when the app is closed. The server keeps only an anonymous phone code, your area and your language."
              : Platform.OS === "web"
                ? "Alarms need notification permission" + (needsHomeScreen() ? " and, on iPhone, GROUND opened from the home screen." : ".")
                : "Raised by this phone when the outlook refreshes (opening the app, or in the background when the phone allows)."}</Text>
          )}
        </Card>
      )}

      {cell && rows.length > 0 && (
        <Card style={{ gap: 10 }}>
          <Text style={s.cardTitle} accessibilityRole="header">Reading the outlook</Text>
          <View style={s.legend}>
            {(["none", "watch", "yellow", "amber", "red"] as const).map((l) => (
              <View key={l} style={[s.legendChip, { backgroundColor: LEVEL[l].bg }]}>
                <Text style={[s.legendText, { color: LEVEL[l].fg }]}>{levelName(lang, l)}</Text>
              </View>
            ))}
          </View>
          <Text style={s.small}>Watch means possible but uncertain. Each day runs 1 pm to 1 pm (Lagos time). Arrows show a change
            since the last outlook; a shield means an operator has checked and activated a warning. Days further ahead are
            less certain, shown by the dots.</Text>
        </Card>
      )}
      {data?.dataNotice ? <Banner kind="warn" icon="alert-circle-outline">{data.dataNotice}</Banner> : null}
      {data?.notice ? <Banner kind="info">{data.notice}</Banner> : null}
    </ScrollView>
  );
}

// ---------------------------------------------------------------- warnings

function Warnings({ server, lang }: { server: string; lang: Language }) {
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
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={load} />} contentContainerStyle={s.pad}>
      {err ? <Banner kind="error">{err}</Banner> : null}
      {rows && rows.length === 0 && (
        <Empty icon="shield-checkmark-outline" title="No active warnings">
          No checked flood or heat warning is in force for the pilot area. Pull down to refresh.
        </Empty>
      )}
      {rows?.map((w) => {
        const col = SEVERITY[w.severity];
        return (
          <View key={w.warningId} style={[u.card, { padding: 0, overflow: "hidden", gap: 0 }]}>
            <View style={[s.warnHead, { backgroundColor: col.bg }]}
                  accessibilityLabel={`${w.severity} ${w.hazard} warning`}>
              <Icon name={hazardIcon(w.hazard)} size={22} color={col.fg} />
              <Text style={[s.warnTitle, { color: col.fg }]}>{w.hazard === "flood" ? "Flood warning" : "Heat warning"}</Text>
              <Icon name="shield-checkmark" size={18} color={col.fg} />
            </View>
            <View style={{ padding: 16, gap: 8 }}>
              <View style={s.metaRow}>
                <Icon name="location-outline" size={15} color={C.muted} />
                <Text style={s.metaText}>{w.area ?? "Part of Yaba–Bariga"}</Text>
              </View>
              <View style={s.metaRow}>
                <Icon name="time-outline" size={15} color={C.muted} />
                <Text style={s.metaText}>Until {lagosTime(w.expiresAt)}</Text>
              </View>
              <Text style={s.message}>{w.message ?? "The wording of this warning is still being checked by reviewers."}</Text>
            </View>
          </View>
        );
      })}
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

  tabs: { flexDirection: "row", backgroundColor: "#fff", borderTopWidth: 1, borderTopColor: C.line, paddingTop: 6, paddingBottom: Platform.OS === "ios" ? 0 : 6 },
  tab: { flex: 1, alignItems: "center", gap: 2, minHeight: 52 },
  tabPill: { paddingHorizontal: 16, paddingVertical: 3, borderRadius: 14 },
  tabPillOn: { backgroundColor: C.accentSoft },
  tabText: { color: C.muted, fontSize: 11.5, fontWeight: "600" },
  tabTextOn: { color: C.accent, fontWeight: "800" },
});
