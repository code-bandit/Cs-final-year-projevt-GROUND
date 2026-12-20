import { StatusBar } from "expo-status-bar";
import * as Location from "expo-location";
import { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator, Pressable, RefreshControl, SafeAreaView, ScrollView, StyleSheet, Text, TextInput, View,
} from "react-native";
import { AdvisorAnswer, api, DEFAULT_API, Language, lagosTime, PublicWarning } from "./src/api";

type Tab = "warnings" | "report" | "ask" | "about";

const LANGS: { code: Language; label: string }[] = [
  { code: "en", label: "English" }, { code: "pcm", label: "Pidgin" }, { code: "yo", label: "Yorùbá" },
];
const SEVERITY_COLOUR = { yellow: "#f4c430", amber: "#f08a24", red: "#d62828" } as const;
const DEPTH: { value: 1 | 2 | 3; label: string; hint: string }[] = [
  { value: 1, label: "Puddles / ankle deep", hint: "You can still walk or drive past" },
  { value: 2, label: "Road blocked", hint: "Knee deep or more; cars or people can't pass" },
  { value: 3, label: "Water in buildings", hint: "Water has entered homes or shops" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("warnings");
  const [lang, setLang] = useState<Language>("en");
  const [server, setServer] = useState(DEFAULT_API);
  return (
    <SafeAreaView style={s.root}>
      <StatusBar style="light" />
      <View style={s.header}>
        <Text style={s.title}>GROUND</Text>
        <Text style={s.subtitle}>Flood and heat risk · Yaba–Bariga · test build</Text>
      </View>
      <View style={s.langs}>
        {LANGS.map((l) => (
          <Pressable key={l.code} onPress={() => setLang(l.code)} style={[s.chip, lang === l.code && s.chipOn]}
                     accessibilityRole="button" accessibilityState={{ selected: lang === l.code }}>
            <Text style={[s.chipText, lang === l.code && s.chipTextOn]}>{l.label}</Text>
          </Pressable>
        ))}
      </View>
      <View style={s.body}>
        {tab === "warnings" && <Warnings server={server} lang={lang} />}
        {tab === "report" && <Report server={server} />}
        {tab === "ask" && <Ask server={server} lang={lang} />}
        {tab === "about" && <About server={server} setServer={setServer} />}
      </View>
      <View style={s.tabs}>
        {(["warnings", "report", "ask", "about"] as Tab[]).map((t) => (
          <Pressable key={t} onPress={() => setTab(t)} style={s.tab} accessibilityRole="tab" accessibilityState={{ selected: tab === t }}>
            <Text style={[s.tabText, tab === t && s.tabTextOn]}>
              {{ warnings: "Warnings", report: "Report", ask: "Ask", about: "About" }[t]}
            </Text>
          </Pressable>
        ))}
      </View>
    </SafeAreaView>
  );
}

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
      .catch((e: Error) => setErr(`Can't reach the GROUND server (${e.message}). Check the address under About.`))
      .finally(() => setBusy(false));
  }, [server, lang]);
  useEffect(load, [load]);
  return (
    <ScrollView refreshControl={<RefreshControl refreshing={busy} onRefresh={load} />} contentContainerStyle={s.pad}>
      {notice ? <Text style={s.notice}>{notice}</Text> : null}
      {err ? <Text style={s.error}>{err}</Text> : null}
      {rows && rows.length === 0 && (
        <View style={s.card}>
          <Text style={s.cardTitle}>No active warnings</Text>
          <Text style={s.muted}>No checked flood or heat warning is in force for the pilot area. Pull down to refresh.</Text>
        </View>
      )}
      {rows?.map((w) => (
        <View key={w.warningId} style={[s.card, { borderLeftColor: SEVERITY_COLOUR[w.severity], borderLeftWidth: 8 }]}>
          <Text style={s.cardTitle}>
            {w.severity.toUpperCase()} {w.hazard === "flood" ? "FLOOD" : "HEAT"} WARNING
          </Text>
          <Text style={s.muted}>{w.area ?? "Part of Yaba–Bariga"} · until {lagosTime(w.expiresAt)}</Text>
          <Text style={s.message}>{w.message ?? "The wording of this warning is still being checked by reviewers."}</Text>
        </View>
      ))}
    </ScrollView>
  );
}

function Report({ server }: { server: string }) {
  const [coords, setCoords] = useState<{ lat: number; lon: number } | null>(null);
  const [locMsg, setLocMsg] = useState("");
  const [severity, setSeverity] = useState<1 | 2 | 3 | null>(null);
  const [place, setPlace] = useState("");
  const [desc, setDesc] = useState("");
  const [result, setResult] = useState("");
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
    setResult("");
    api.report(server, { lat: coords.lat, lon: coords.lon, severity, placeText: place, description: desc,
                         observedAt: new Date().toISOString() })
      .then((r) => { setResult(r.message); setSeverity(null); setPlace(""); setDesc(""); })
      .catch((e: Error) => setResult(e.message))
      .finally(() => setBusy(false));
  };

  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Text style={s.notice}>This does not call emergency services. In an emergency call 112 or 767.</Text>
      <Text style={s.h2}>1. Where is the flooding?</Text>
      <Pressable style={s.button} onPress={locate} accessibilityRole="button">
        <Text style={s.buttonText}>{coords ? "Update my location" : "Use my location"}</Text>
      </Pressable>
      {locMsg ? <Text style={s.muted}>{locMsg}</Text> : null}
      <TextInput style={s.input} placeholder="Street or landmark (e.g. Herbert Macaulay Way by Yaba bus stop)"
                 value={place} onChangeText={setPlace} maxLength={120} />
      <Text style={s.h2}>2. How bad is it?</Text>
      {DEPTH.map((d) => (
        <Pressable key={d.value} onPress={() => setSeverity(d.value)} style={[s.option, severity === d.value && s.optionOn]}
                   accessibilityRole="radio" accessibilityState={{ checked: severity === d.value }}>
          <Text style={s.cardTitle}>{d.label}</Text>
          <Text style={s.muted}>{d.hint}</Text>
        </Pressable>
      ))}
      <Text style={s.h2}>3. Anything else? (optional)</Text>
      <TextInput style={[s.input, { height: 80 }]} multiline maxLength={500} value={desc} onChangeText={setDesc}
                 placeholder="What you see. Please don't include names or phone numbers." />
      <Pressable style={[s.button, (!coords || !severity || busy) && s.buttonOff]} disabled={!coords || !severity || busy}
                 onPress={send} accessibilityRole="button">
        {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.buttonText}>Send report</Text>}
      </Pressable>
      {!coords && <Text style={s.muted}>Your location is needed to send a report.</Text>}
      {result ? <Text style={s.result}>{result}</Text> : null}
    </ScrollView>
  );
}

function Ask({ server, lang }: { server: string; lang: Language }) {
  const [q, setQ] = useState("");
  const [a, setA] = useState<AdvisorAnswer | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const ask = () => {
    if (!q.trim()) return;
    setBusy(true); setErr(""); setA(null);
    api.ask(server, q.trim(), lang).then(setA).catch((e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <ScrollView contentContainerStyle={s.pad} keyboardShouldPersistTaps="handled">
      <Text style={s.muted}>Ask about staying safe in floods or heat, or about a GROUND warning.</Text>
      <TextInput style={[s.input, { height: 70 }]} multiline maxLength={500} value={q} onChangeText={setQ}
                 placeholder="e.g. Is it safe to walk through flood water?" />
      <Pressable style={[s.button, (busy || !q.trim()) && s.buttonOff]} disabled={busy || !q.trim()} onPress={ask}
                 accessibilityRole="button">
        {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.buttonText}>Ask</Text>}
      </Pressable>
      {err ? <Text style={s.error}>{err}</Text> : null}
      {a && (
        <View style={s.card}>
          <Text style={s.message}>{a.answer}</Text>
          {a.sources.length > 0 && <Text style={s.muted}>From: {a.sources.map((x) => x.title).join("; ")}</Text>}
          <Text style={s.notice}>{a.notice}</Text>
        </View>
      )}
    </ScrollView>
  );
}

function About({ server, setServer }: { server: string; setServer: (v: string) => void }) {
  const [draft, setDraft] = useState(server);
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Text style={s.h2}>About GROUND</Text>
      <Text style={s.message}>
        GROUND is a final-year research project that estimates flood and heat risk one day ahead for small areas of
        Yaba and Bariga, Lagos. It is experimental and is not an official warning service: follow LASEMA, NEMA and NiMet.
        Only warnings checked and activated by a trained operator appear here.
      </Text>
      <Text style={s.h2}>Privacy</Text>
      <Text style={s.message}>
        No account, name or phone number is asked for. A report stores your position rounded to about 100 m, the time,
        how deep the water is and what you write. Reviewers read reports to check the research model.
      </Text>
      <Text style={s.h2}>Server (testers)</Text>
      <TextInput style={s.input} value={draft} onChangeText={setDraft} autoCapitalize="none" autoCorrect={false}
                 placeholder="http://192.168.x.x:5080" />
      <Pressable style={s.button} onPress={() => setServer(draft.trim())} accessibilityRole="button">
        <Text style={s.buttonText}>Save address</Text>
      </Pressable>
      <Text style={s.muted}>Current: {server}</Text>
    </ScrollView>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#f4f6f8" },
  header: { backgroundColor: "#1d3557", paddingTop: 40, paddingBottom: 12, paddingHorizontal: 16 },
  title: { color: "#fff", fontSize: 22, fontWeight: "700" },
  subtitle: { color: "#d8e2ef", fontSize: 13, marginTop: 2 },
  langs: { flexDirection: "row", gap: 8, padding: 10, backgroundColor: "#fff" },
  chip: { borderWidth: 1, borderColor: "#c4ccd6", borderRadius: 16, paddingVertical: 5, paddingHorizontal: 12 },
  chipOn: { backgroundColor: "#1d3557", borderColor: "#1d3557" },
  chipText: { color: "#1d3557", fontSize: 14 },
  chipTextOn: { color: "#fff" },
  body: { flex: 1 },
  pad: { padding: 16, gap: 12 },
  card: { backgroundColor: "#fff", borderRadius: 10, padding: 14, gap: 6, borderLeftColor: "#c4ccd6", borderLeftWidth: 4 },
  cardTitle: { fontSize: 16, fontWeight: "700", color: "#1b1f24" },
  message: { fontSize: 16, lineHeight: 23, color: "#1b1f24" },
  muted: { fontSize: 14, color: "#5b6573" },
  notice: { fontSize: 13, color: "#6b4e00", backgroundColor: "#fff6d6", padding: 10, borderRadius: 8 },
  error: { fontSize: 14, color: "#9b1c1c", backgroundColor: "#fde8e8", padding: 10, borderRadius: 8 },
  result: { fontSize: 15, color: "#14532d", backgroundColor: "#e3f6e8", padding: 10, borderRadius: 8 },
  h2: { fontSize: 17, fontWeight: "700", color: "#1d3557", marginTop: 4 },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: "#c4ccd6", borderRadius: 8, padding: 12, fontSize: 16,
           textAlignVertical: "top" },
  option: { backgroundColor: "#fff", borderWidth: 2, borderColor: "#e2e7ed", borderRadius: 10, padding: 12, minHeight: 48 },
  optionOn: { borderColor: "#1d3557", backgroundColor: "#eef3fa" },
  button: { backgroundColor: "#1d3557", borderRadius: 10, paddingVertical: 14, alignItems: "center", minHeight: 48 },
  buttonOff: { backgroundColor: "#9aa6b5" },
  buttonText: { color: "#fff", fontSize: 16, fontWeight: "700" },
  tabs: { flexDirection: "row", borderTopWidth: 1, borderTopColor: "#dde3ea", backgroundColor: "#fff" },
  tab: { flex: 1, alignItems: "center", paddingVertical: 14, minHeight: 48 },
  tabText: { color: "#5b6573", fontSize: 15 },
  tabTextOn: { color: "#1d3557", fontWeight: "700" },
});
