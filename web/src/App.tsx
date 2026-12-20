import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, lagos } from "./api";
import type { CitizenReport, Hazard, Label, Meta, Prediction, User, Warning, WarningEvent } from "./api";
import { LEVEL_COLOUR, MapView } from "./MapView";
import { Templates, WarningMessages } from "./Templates";

type Tab = "predictions" | "warnings" | "review" | "reports" | "templates";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checked, setChecked] = useState(false);
  useEffect(() => {
    api.me().then(setUser).catch(() => setUser(null)).finally(() => setChecked(true));
  }, []);
  if (!checked) return null;
  if (!user) return <Login onIn={setUser} />;
  return <Dashboard user={user} onOut={() => api.logout().then(() => setUser(null))} />;
}

function Login({ onIn }: { onIn: (u: User) => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  return (
    <form
      className="login"
      onSubmit={(e) => {
        e.preventDefault();
        api.login(u, p).then(onIn).catch(() => setErr("Wrong username or password."));
      }}
    >
      <h1>GROUND review dashboard</h1>
      <p className="muted">For operators and label reviewers. Experimental research output.</p>
      <label>Username<input value={u} onChange={(e) => setU(e.target.value)} autoFocus /></label>
      <label>Password<input type="password" value={p} onChange={(e) => setP(e.target.value)} /></label>
      {err && <p className="error">{err}</p>}
      <button type="submit">Sign in</button>
    </form>
  );
}

function Dashboard({ user, onOut }: { user: User; onOut: () => void }) {
  const [tab, setTab] = useState<Tab>("predictions");
  const [meta, setMeta] = useState<Meta | null>(null);
  return (
    <div className="app">
      <header>
        <div className="brand">GROUND · flood and heat impact (pilot: Yaba–Bariga)</div>
        <nav>
          <button className={tab === "predictions" ? "on" : ""} onClick={() => setTab("predictions")}>Predictions</button>
          <button className={tab === "warnings" ? "on" : ""} onClick={() => setTab("warnings")}>Warnings</button>
          {user.role === "reviewer" && (
            <button className={tab === "review" ? "on" : ""} onClick={() => setTab("review")}>Review queue</button>
          )}
          {user.role === "reviewer" && (
            <button className={tab === "reports" ? "on" : ""} onClick={() => setTab("reports")}>Resident reports</button>
          )}
          <button className={tab === "templates" ? "on" : ""} onClick={() => setTab("templates")}>Messages</button>
        </nav>
        <div className="who">
          {user.username} ({user.role}) <button className="link" onClick={onOut}>Sign out</button>
        </div>
      </header>
      <MetaBanner meta={meta} />
      {tab === "predictions" && <Predictions onMeta={setMeta} />}
      {tab === "warnings" && <Warnings user={user} onMeta={setMeta} />}
      {tab === "review" && <ReviewQueue onMeta={setMeta} />}
      {tab === "reports" && <Reports />}
      {tab === "templates" && <Templates user={user} onMeta={setMeta} />}
    </div>
  );
}

function MetaBanner({ meta }: { meta: Meta | null }) {
  if (!meta) return null;
  const fresh = Object.entries(meta.dataFreshness ?? {});
  const demo = meta.modelVersion?.startsWith("demo");
  const replay = meta.modelVersion?.match(/^replay-(\d{4})(\d{2})(\d{2})/);
  return (
    <section className={`banner ${demo || replay ? "demo" : ""}`}>
      <strong>
        {demo ? "DEMO DATA, NOT A MODEL. " : ""}
        {replay ? `TEST REPLAY: the trained model on the weather of ${replay[3]}/${replay[2]}/${replay[1]}, re-dated to today. ` : ""}
        {meta.notice}
      </strong>
      <span>Issued {lagos(meta.issueTime)}</span>
      <span>Window {lagos(meta.windowStart)} → {lagos(meta.windowEnd)}</span>
      <span>Model {meta.modelVersion ?? "–"}</span>
      <span>
        Freshness:{" "}
        {fresh.length
          ? fresh.map(([k, v]) => `${k} ${v.age_hours != null ? `${v.age_hours} h` : ""} ${v.status ?? ""}`).join(" · ")
          : "unknown"}
      </span>
    </section>
  );
}

// ---------------------------------------------------------------- predictions

type SortKey = "score" | "level" | "cellId";
const LEVEL_ORDER = { Warning: 0, Watch: 1, "Insufficient data": 2, "No alert": 3 } as const;

function Predictions({ onMeta }: { onMeta: (m: Meta) => void }) {
  const [hazard, setHazard] = useState<Hazard>("flood");
  const [rows, setRows] = useState<Prediction[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>("level");
  const [history, setHistory] = useState<Prediction[]>([]);
  useEffect(() => {
    api.predictions(hazard).then((r) => { setRows(r.data); onMeta(r.meta); });
  }, [onMeta, hazard]);
  useEffect(() => {
    if (sel) api.history(sel, hazard).then((r) => setHistory(r.data));
  }, [sel, hazard]);
  const sorted = useMemo(() => {
    const r = [...rows];
    if (sort === "score") r.sort((a, b) => b.score - a.score);
    if (sort === "cellId") r.sort((a, b) => a.cellId.localeCompare(b.cellId));
    if (sort === "level") r.sort((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level] || b.score - a.score);
    return r;
  }, [rows, sort]);
  const counts = useMemo(() => rows.reduce<Record<string, number>>((c, p) => ({ ...c, [p.level]: (c[p.level] ?? 0) + 1 }), {}), [rows]);
  const current = rows.find((p) => p.cellId === sel) ?? null;
  const onSelect = useCallback((c: string) => setSel(c), []);
  const picker = (
    <div className="hazards">
      {(["flood", "heat"] as Hazard[]).map((h) => (
        <button key={h} className={hazard === h ? "on" : ""} onClick={() => { setHazard(h); setSel(null); }}>
          {h === "flood" ? "Flood" : "Heat"}
        </button>
      ))}
    </div>
  );
  if (!rows.length) return <>{picker}<p className="empty">No {hazard} predictions yet. The daily job hasn't produced a run.</p></>;
  return (
    <main className="split">
      <div>
        {picker}
        <div className="legend">
          {(Object.keys(LEVEL_COLOUR) as (keyof typeof LEVEL_COLOUR)[]).map((l) => (
            <span key={l}><i style={{ background: LEVEL_COLOUR[l] }} /> {l} ({counts[l] ?? 0})</span>
          ))}
        </div>
        <MapView predictions={rows} selected={sel} onSelect={onSelect} />
      </div>
      <div className="side">
        {current ? <CellDetail p={current} history={history} onClose={() => setSel(null)} /> : (
          <>
            <div className="sortbar">
              Sort by{" "}
              <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                <option value="level">level</option><option value="score">score</option><option value="cellId">cell</option>
              </select>
            </div>
            <table>
              <thead><tr><th>Cell</th><th>Level</th><th>Score</th><th>Set</th><th>Top driver</th></tr></thead>
              <tbody>
                {sorted.map((p) => (
                  <tr key={p.cellId} onClick={() => setSel(p.cellId)}>
                    <td className="mono">{p.cellId.slice(-7)}</td>
                    <td><span className="pill" style={{ background: LEVEL_COLOUR[p.level] }}>{p.level}</span></td>
                    <td>{p.score.toFixed(2)}</td>
                    <td className="mono">{setText(p)}</td>
                    <td className="muted">{p.drivers[0]?.text ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </main>
  );
}

const setText = (p: Prediction) =>
  p.conformalSet == null ? "–" : p.emptySet || p.conformalSet.length === 0 ? "{ } (uncertain)" :
  `{${p.conformalSet.map((c) => (c ? "impact" : "no impact")).join(", ")}}`;

function CellDetail({ p, history, onClose }: { p: Prediction; history: Prediction[]; onClose: () => void }) {
  return (
    <div className="detail">
      <button className="link" onClick={onClose}>← all cells</button>
      <h2 className="mono">{p.cellId}</h2>
      <p><span className="pill" style={{ background: LEVEL_COLOUR[p.level] }}>{p.level}</span>{" "}
        score {p.score.toFixed(2)}{p.probability != null ? ` · probability ${(p.probability * 100).toFixed(0)}%` : " · probability not yet validated"}
      </p>
      <p className="muted">Prediction set {setText(p)}. Window {lagos(p.windowStart)} → {lagos(p.windowEnd)}.</p>
      <h3>Why (top drivers)</h3>
      {p.drivers.length ? (
        <ul className="drivers">{p.drivers.map((d) => <li key={d.feature}>{d.text} <span className="muted">(+{d.contribution.toFixed(2)})</span></li>)}</ul>
      ) : <p className="muted">No single factor stands out.</p>}
      <h3>History</h3>
      <table>
        <thead><tr><th>Issued</th><th>Level</th><th>Score</th><th>Model</th></tr></thead>
        <tbody>{history.map((h) => (
          <tr key={h.predictionId}><td>{lagos(h.issueTime)}</td><td>{h.level}</td><td>{h.score.toFixed(2)}</td><td className="mono">{h.modelVersion}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- warnings

function Warnings({ user, onMeta }: { user: User; onMeta: (m: Meta) => void }) {
  const [status, setStatus] = useState("draft");
  const [rows, setRows] = useState<Warning[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [events, setEvents] = useState<WarningEvent[]>([]);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.warnings(status || undefined).then((r) => { setRows(r.data); onMeta(r.meta); }), [status, onMeta]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (open) api.events(open).then((r) => setEvents(r.data)); }, [open, rows]);
  const act = async (w: Warning, kind: "activate" | "cancel") => {
    const reason = window.prompt(kind === "activate"
      ? "Reason for activating (required, kept in the audit log):"
      : "Reason for cancelling (required, kept in the audit log):");
    if (!reason?.trim()) return;
    try {
      await (kind === "activate" ? api.activate(w.warningId, reason) : api.cancel(w.warningId, reason));
      setMsg(`${kind === "activate" ? "Activated" : "Cancelled"} ${w.cellId.slice(-7)}.`);
      setOpen(w.warningId);
      load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  };
  return (
    <main className="single">
      <div className="sortbar">
        Status{" "}
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="draft">draft</option><option value="active">active</option>
          <option value="expired">expired</option><option value="cancelled">cancelled</option><option value="">all</option>
        </select>
        {user.role !== "operator" && <span className="muted"> · only operators can activate or cancel</span>}
        {msg && <span className="note">{msg}</span>}
      </div>
      {!rows.length ? <p className="empty">No {status || ""} warnings.</p> : (
        <table>
          <thead><tr><th>Cell</th><th>Status</th><th>Severity</th><th>Expires</th><th>Reason</th><th /></tr></thead>
          <tbody>
            {rows.map((w) => (
              <Fragment key={w.warningId}>
                <tr className={open === w.warningId ? "open" : ""} onClick={() => setOpen(open === w.warningId ? null : w.warningId)}>
                  <td className="mono">{w.cellId.slice(-7)}</td>
                  <td>{w.status}{w.replacesWarningId ? " (replacement)" : ""}</td>
                  <td><span className={`sev ${w.severity}`}>{w.severity}</span></td>
                  <td>{lagos(w.expiresAt)}</td>
                  <td className="muted">{w.reason}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    {user.role === "operator" && w.status === "draft" && <button onClick={() => act(w, "activate")}>Activate</button>}
                    {user.role === "operator" && (w.status === "draft" || w.status === "active") && <button className="secondary" onClick={() => act(w, "cancel")}>Cancel</button>}
                  </td>
                </tr>
                {open === w.warningId && (
                  <tr className="history"><td colSpan={6}>
                    <WarningMessages warningId={w.warningId} />
                    <strong>Audit history</strong>
                    <ol>{events.map((e) => (
                      <li key={e.eventId}>{lagos(e.at)}: {e.fromStatus ?? "–"} → {e.toStatus} by <b>{e.actor}</b>: {e.reason}</li>
                    ))}</ol>
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}

// ---------------------------------------------------------------- review queue

const SEVERITY_TEXT = { 1: "1 nuisance", 2: "2 road impassable", 3: "3 water in buildings" } as const;

function Reports() {
  const [status, setStatus] = useState("new");
  const [rows, setRows] = useState<CitizenReport[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const load = useCallback(() => { api.reports(status).then(setRows).catch((e) => setMsg(String(e.message ?? e))); }, [status]);
  useEffect(load, [load]);
  const decide = (r: CitizenReport, d: "accept" | "reject") =>
    api.reviewReport(r.reportId, d, notes[r.reportId] ?? "")
      .then(() => { setMsg(`Report ${d}ed.`); load(); })
      .catch((e) => setMsg(String(e.message ?? e)));
  return (
    <main className="single">
      <p className="muted">
        Reports sent from the resident app. Check each against rain on that day and the place before accepting.
        Accepted reports become evidence rows: <a href={api.evidenceCsvUrl}>download evidence CSV</a> and save it in
        ml/data/raw/evidence/, then run the evidence and labels steps.
      </p>
      <div className="sortbar">
        {["new", "accepted", "rejected"].map((s) => (
          <button key={s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>{s}</button>
        ))}
      </div>
      {msg && <p className="muted">{msg}</p>}
      {!rows.length && <p className="empty">No {status} reports.</p>}
      <table>
        <thead><tr><th>Seen (Lagos)</th><th>Place</th><th>Position</th><th>Severity</th><th>Description</th><th>Decision</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.reportId}>
              <td>{lagos(r.observedAt)}</td>
              <td>{r.placeText || "–"}</td>
              <td><a href={`https://www.openstreetmap.org/?mlat=${r.lat}&mlon=${r.lon}#map=17/${r.lat}/${r.lon}`} target="_blank" rel="noreferrer">{r.lat.toFixed(3)}, {r.lon.toFixed(3)}</a></td>
              <td>{SEVERITY_TEXT[r.severity]}</td>
              <td>{r.description || "–"}</td>
              <td>
                {r.status === "new" ? (
                  <>
                    <input placeholder="one-line note" value={notes[r.reportId] ?? ""}
                           onChange={(e) => setNotes({ ...notes, [r.reportId]: e.target.value })} />
                    <button onClick={() => decide(r, "accept")}>Accept</button>
                    <button onClick={() => decide(r, "reject")}>Reject</button>
                  </>
                ) : `${r.status} by ${r.reviewedBy}: ${r.reviewNote}`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}

function ReviewQueue({ onMeta }: { onMeta: (m: Meta) => void }) {
  const [rows, setRows] = useState<Label[]>([]);
  const [cur, setCur] = useState<Label | null>(null);
  const [label, setLabel] = useState<string>("unknown");
  const [basis, setBasis] = useState("");
  const [why, setWhy] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.reviewQueue().then((r) => { setRows(r.data); onMeta(r.meta); }), [onMeta]);
  useEffect(() => { load(); }, [load]);
  const submit = async () => {
    if (!cur) return;
    try {
      await api.review(cur.labelId, label === "unknown" ? null : Number(label), label === "0" ? basis : null, why);
      setMsg(`Saved ${cur.cellId.slice(-7)}.`);
      setCur(null); setWhy(""); setBasis(""); setLabel("unknown");
      load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  };
  return (
    <main className="split">
      <div className="side">
        <p className="muted">{rows.length} cell-windows to review. No report means unknown, never 0. A 0 needs a basis.</p>
        <table>
          <thead><tr><th>Cell</th><th>Window (Lagos)</th><th>Protocol</th></tr></thead>
          <tbody>{rows.map((l) => (
            <tr key={l.labelId} className={cur?.labelId === l.labelId ? "open" : ""} onClick={() => setCur(l)}>
              <td className="mono">{l.cellId.slice(-7)}</td><td>{lagos(l.windowStart)}</td>
              <td>{l.value == null ? "unknown" : l.value}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <div className="detail">
        {!cur ? <p className="muted">Pick a row to review it.</p> : (
          <>
            <h2 className="mono">{cur.cellId}</h2>
            <p>{lagos(cur.windowStart)} → {lagos(cur.windowEnd)}</p>
            <label>Did flooding with real impact happen here in this window?
              <select value={label} onChange={(e) => setLabel(e.target.value)}>
                <option value="1">1: yes (road impassable or water in buildings)</option>
                <option value="0">0: no, and I have a basis</option>
                <option value="unknown">unknown</option>
              </select>
            </label>
            {label === "0" && (
              <label>Basis
                <select value={basis} onChange={(e) => setBasis(e.target.value)}>
                  <option value="">choose…</option>
                  <option value="dry_window">dry window (under 5 mm observed)</option>
                  <option value="reviewer_confirmed">a source says no flooding here that day</option>
                  <option value="sar_no_new_water">radar shows no new water</option>
                </select>
              </label>
            )}
            <label>Rationale (one line, name your source)<input value={why} onChange={(e) => setWhy(e.target.value)} /></label>
            <button onClick={submit}>Save review</button>
            {msg && <p className="note">{msg}</p>}
          </>
        )}
      </div>
    </main>
  );
}
