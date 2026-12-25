import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, ApiError, lagos } from "./api";
import type { CitizenReport, Hazard, Label, Meta, Prediction, User, Warning, WarningEvent } from "./api";
import { LEVEL_COLOUR, MapView } from "./MapView";
import { Stat, Templates, WarningMessages } from "./Templates";
import {
  BellIcon, ChatIcon, CheckIcon, ClockIcon, DialogHost, Empty, FloodIcon, HazardIcon, HeatIcon, InboxIcon, InfoIcon,
  Logo, LogoutIcon, MapIcon, Segmented, SeverityChip, severityOf, useAsk, useToast,
} from "./ui";

type Tab = "predictions" | "warnings" | "review" | "reports" | "templates";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checked, setChecked] = useState(false);
  useEffect(() => {
    api.me().then(setUser).catch(() => setUser(null)).finally(() => setChecked(true));
  }, []);
  if (!checked) return <div className="boot"><Logo size={40} /></div>;
  return (
    <DialogHost>
      {user ? <Dashboard user={user} onOut={() => api.logout().then(() => setUser(null))} /> : <Login onIn={setUser} />}
    </DialogHost>
  );
}

function Login({ onIn }: { onIn: (u: User) => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="loginpage">
      <aside className="loginart">
        <div className="brandrow"><Logo size={36} /><span>GROUND</span></div>
        <div className="pitch">
          <h1>Flood and heat impact forecasts for Lagos neighbourhoods.</h1>
          <p>Pilot area: Yaba–Bariga, 55 neighbourhood cells, forecast up to two weeks ahead.</p>
          <ul>
            <li><FloodIcon size={18} /> Flood impact, next 24 hours and 14-day outlook</li>
            <li><HeatIcon size={18} /> Heat stress, from the same forecasts</li>
            <li><ChatIcon size={18} /> Warnings in English, Pidgin and Yoruba</li>
          </ul>
        </div>
        <div className="hexes" aria-hidden="true" />
        <p className="fine">Redeemer's University · Experimental research output</p>
      </aside>
      <form className="loginform" onSubmit={(e) => {
        e.preventDefault();
        setBusy(true); setErr("");
        api.login(u, p).then(onIn)
          .catch((e) => setErr(e instanceof ApiError && e.status === 429
            ? "Too many failed sign-ins. Wait 15 minutes, then try again."
            : "Wrong username or password."))
          .finally(() => setBusy(false));
      }}>
        <h2>Sign in</h2>
        <p className="muted">For operators and reviewers.</p>
        <label className="field"><span>Username</span>
          <input value={u} onChange={(e) => setU(e.target.value)} autoFocus autoComplete="username" />
        </label>
        <label className="field"><span>Password</span>
          <input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" />
        </label>
        {err && <p className="error">{err}</p>}
        <button type="submit" className="btn primary block" disabled={busy || !u || !p}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

function Dashboard({ user, onOut }: { user: User; onOut: () => void }) {
  const [tab, setTab] = useState<Tab>("predictions");
  const [meta, setMeta] = useState<Meta | null>(null);
  const tabs: { id: Tab; label: string; icon: ReactNode; show: boolean }[] = [
    { id: "predictions", label: "Predictions", icon: <MapIcon />, show: true },
    { id: "warnings", label: "Warnings", icon: <BellIcon />, show: true },
    { id: "review", label: "Review queue", icon: <CheckIcon />, show: user.role === "reviewer" },
    { id: "reports", label: "Resident reports", icon: <InboxIcon />, show: user.role === "reviewer" },
    { id: "templates", label: "Messages", icon: <ChatIcon />, show: true },
  ];
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <Logo />
          <div><b>GROUND</b><span>Yaba–Bariga pilot</span></div>
        </div>
        <nav>
          {tabs.filter((t) => t.show).map((t) => (
            <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)}>{t.icon}{t.label}</button>
          ))}
        </nav>
        <div className="who">
          <span className="avatar">{user.username.slice(0, 2).toUpperCase()}</span>
          <div><b>{user.username}</b><span>{user.role}</span></div>
          <button className="iconbtn" onClick={onOut} title="Sign out" aria-label="Sign out"><LogoutIcon /></button>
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
    <section className={`notice ${demo || replay ? "alert" : ""}`}>
      <InfoIcon />
      <div className="notice-main">
        <strong>
          {demo ? "Demo data, not a model. " : ""}
          {replay ? `Test replay: the trained model on the weather of ${replay[3]}/${replay[2]}/${replay[1]}, re-dated to today. ` : ""}
        </strong>
        {meta.notice}
      </div>
      <div className="notice-facts">
        <span><ClockIcon /> Issued {lagos(meta.issueTime)}</span>
        <span>Window {lagos(meta.windowStart)} → {lagos(meta.windowEnd)}</span>
        <span className="mono">{meta.modelVersion ?? "–"}</span>
        <span>
          {fresh.length
            ? fresh.map(([k, v]) => `${k} ${v.age_hours != null ? `${v.age_hours} h` : ""} ${v.status ?? ""}`.trim()).join(" · ")
            : "freshness unknown"}
        </span>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- predictions

type SortKey = "score" | "level" | "cellId";
const LEVEL_ORDER = { Warning: 0, Watch: 1, "Insufficient data": 2, "No alert": 3 } as const;

function Predictions({ onMeta }: { onMeta: (m: Meta) => void }) {
  const [hazard, setHazard] = useState<Hazard>("flood");
  const [rows, setRows] = useState<Prediction[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>("level");
  const [history, setHistory] = useState<Prediction[]>([]);
  useEffect(() => {
    setLoaded(false);
    api.predictions(hazard).then((r) => { setRows(r.data); onMeta(r.meta); }).catch(() => setRows([])).finally(() => setLoaded(true));
  }, [onMeta, hazard]);
  useEffect(() => {
    if (sel) api.history(sel, hazard).then((r) => setHistory(r.data)).catch(() => setHistory([]));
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
  return (
    <main className="page">
      <div className="pagehead">
        <div>
          <h1>{hazard === "flood" ? "Flood" : "Heat"} impact, next 24 hours</h1>
          <p className="muted">Each hexagon is one neighbourhood cell. Click a cell for its drivers and history.</p>
        </div>
        <Segmented value={hazard} onChange={(h) => { setHazard(h); setSel(null); }} options={[
          { value: "flood" as Hazard, label: <><FloodIcon /> Flood</> },
          { value: "heat" as Hazard, label: <><HeatIcon /> Heat</> },
        ]} />
      </div>
      {loaded && !rows.length ? (
        <Empty icon={<HazardIcon hazard={hazard} size={22} />} title={`No ${hazard} predictions yet`}>
          The daily job hasn't produced a run.
        </Empty>
      ) : (
        <>
          <div className="statrow">
            {(Object.keys(LEVEL_COLOUR) as (keyof typeof LEVEL_COLOUR)[]).map((l) => (
              <Stat key={l} n={counts[l] ?? 0} label={l} color={LEVEL_COLOUR[l]} />
            ))}
          </div>
          <div className="split">
            <div className="card mapcard">
              <MapView predictions={rows} selected={sel} onSelect={onSelect} />
            </div>
            <div className="card side">
              {current ? <CellDetail p={current} history={history} onClose={() => setSel(null)} /> : (
                <>
                  <div className="cardhead">
                    <h3>Cells <span className="muted">({rows.length})</span></h3>
                    <Segmented value={sort} onChange={setSort} options={[
                      { value: "level" as SortKey, label: "Level" }, { value: "score" as SortKey, label: "Score" },
                      { value: "cellId" as SortKey, label: "Cell" }]} />
                  </div>
                  <ul className="celllist">
                    {sorted.map((p) => (
                      <li key={p.cellId} onClick={() => setSel(p.cellId)} style={{ ["--c" as string]: LEVEL_COLOUR[p.level] }}>
                        <div className="cl-top">
                          <span className="mono cellid">{p.cellId.slice(-7)}</span>
                          <span className="pill" style={{ background: LEVEL_COLOUR[p.level] }}>{p.level}</span>
                          <Meter v={p.score} color={LEVEL_COLOUR[p.level]} />
                        </div>
                        <div className="cl-sub">{p.drivers[0]?.text ?? "No single factor stands out."}</div>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </div>
        </>
      )}
    </main>
  );
}

function Meter({ v, color }: { v: number; color: string }) {
  return (
    <span className="meter" title={`score ${v.toFixed(2)}`}>
      <span className="track"><span className="fill" style={{ width: `${Math.max(2, Math.min(100, v * 100))}%`, background: color }} /></span>
      <span className="num">{v.toFixed(2)}</span>
    </span>
  );
}

const setText = (p: Prediction) =>
  p.conformalSet == null ? "–" : p.emptySet || p.conformalSet.length === 0 ? "{ } (uncertain)" :
  `{${p.conformalSet.map((c) => (c ? "impact" : "no impact")).join(", ")}}`;

function CellDetail({ p, history, onClose }: { p: Prediction; history: Prediction[]; onClose: () => void }) {
  const max = Math.max(0.0001, ...p.drivers.map((d) => d.contribution));
  return (
    <div className="detail">
      <button className="backlink" onClick={onClose}>← All cells</button>
      <div className="detailhead" style={{ ["--c" as string]: LEVEL_COLOUR[p.level] }}>
        <span className="pill lg" style={{ background: LEVEL_COLOUR[p.level] }}>{p.level}</span>
        <div>
          <h2 className="mono">{p.cellId}</h2>
          <p className="muted small">Window {lagos(p.windowStart)} → {lagos(p.windowEnd)}</p>
        </div>
      </div>
      <div className="kv">
        <div><span>Score</span><b>{p.score.toFixed(2)}</b></div>
        <div><span>Probability</span><b>{p.probability != null ? `${(p.probability * 100).toFixed(0)}%` : "not validated"}</b></div>
        <div><span>Prediction set</span><b className="mono">{setText(p)}</b></div>
      </div>
      <h3>Why: top drivers</h3>
      {p.drivers.length ? (
        <ul className="drivers">{p.drivers.map((d) => (
          <li key={d.feature}>
            <span>{d.text}</span>
            <span className="dbar"><span style={{ width: `${(d.contribution / max) * 100}%` }} /></span>
            <span className="muted small">+{d.contribution.toFixed(2)}</span>
          </li>
        ))}</ul>
      ) : <p className="muted">No single factor stands out.</p>}
      <h3>History</h3>
      <table className="tbl">
        <thead><tr><th>Issued</th><th>Level</th><th>Score</th><th>Model</th></tr></thead>
        <tbody>{history.map((h) => (
          <tr key={h.predictionId}>
            <td>{lagos(h.issueTime)}</td>
            <td><span className="dot" style={{ background: LEVEL_COLOUR[h.level] }} />{h.level}</td>
            <td>{h.score.toFixed(2)}</td><td className="mono small">{h.modelVersion}</td>
          </tr>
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
  const ask = useAsk();
  const [toast, show] = useToast();
  const load = useCallback(() => api.warnings(status || undefined).then((r) => { setRows(r.data); onMeta(r.meta); }).catch(() => setRows([])), [status, onMeta]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (open) api.events(open).then((r) => setEvents(r.data)).catch(() => setEvents([])); }, [open, rows]);
  const act = async (w: Warning, kind: "activate" | "cancel") => {
    const v = await ask({
      title: kind === "activate" ? "Activate warning" : "Cancel warning",
      body: <p className="muted">Cell <span className="mono">{w.cellId.slice(-7)}</span>, <SeverityChip severity={w.severity} />.
        The reason is kept in the audit log.</p>,
      fields: [{ name: "reason", label: "Reason", kind: "textarea", required: true }],
      confirm: kind === "activate" ? "Activate" : "Cancel warning",
      danger: kind === "cancel",
    });
    if (!v) return;
    try {
      await (kind === "activate" ? api.activate(w.warningId, v.reason) : api.cancel(w.warningId, v.reason));
      show(`${kind === "activate" ? "Activated" : "Cancelled"} ${w.cellId.slice(-7)}.`);
      setOpen(w.warningId);
      load();
    } catch (e) {
      show(e instanceof ApiError ? e.message : "Something went wrong.", "err");
    }
  };
  return (
    <main className="page">
      <div className="pagehead">
        <div>
          <h1>Warnings</h1>
          <p className="muted">Drafts come from the model. {user.role === "operator"
            ? "Activate or cancel each with a reason." : "Only operators can activate or cancel."}</p>
        </div>
        <Segmented value={status} onChange={setStatus} options={[
          { value: "draft", label: "Draft" }, { value: "active", label: "Active" }, { value: "expired", label: "Expired" },
          { value: "cancelled", label: "Cancelled" }, { value: "", label: "All" }]} />
      </div>
      {!rows.length ? <Empty icon={<BellIcon size={22} />} title={`No ${status || ""} warnings`}>
        Warnings appear here when a run puts a cell at Warning level.</Empty> : (
        <div className="card flush">
          <table className="tbl warn">
            <thead><tr><th>Severity</th><th>Cell</th><th>Status</th><th>Expires</th><th>Reason</th><th /></tr></thead>
            <tbody>
              {rows.map((w) => (
                <Fragment key={w.warningId}>
                  <tr className={`click ${open === w.warningId ? "open" : ""}`} style={{ ["--c" as string]: severityOf(w.severity).bg }}
                      onClick={() => setOpen(open === w.warningId ? null : w.warningId)}>
                    <td><SeverityChip severity={w.severity} /></td>
                    <td className="mono">{w.cellId.slice(-7)}</td>
                    <td><span className={`state ${w.status}`}>{w.status}</span>{w.replacesWarningId ? <span className="muted small"> · replacement</span> : ""}</td>
                    <td>{lagos(w.expiresAt)}</td>
                    <td className="muted">{w.reason}</td>
                    <td className="right" onClick={(e) => e.stopPropagation()}>
                      {user.role === "operator" && w.status === "draft" && <button className="btn primary sm" onClick={() => act(w, "activate")}>Activate</button>}
                      {user.role === "operator" && (w.status === "draft" || w.status === "active") && <button className="btn ghost sm" onClick={() => act(w, "cancel")}>Cancel</button>}
                    </td>
                  </tr>
                  {open === w.warningId && (
                    <tr className="expand"><td colSpan={6}>
                      <WarningMessages warningId={w.warningId} />
                      <h4>Audit history</h4>
                      <ol className="timeline">{events.map((e) => (
                        <li key={e.eventId}><span className="muted small">{lagos(e.at)}</span>
                          <span>{e.fromStatus ?? "–"} → <b>{e.toStatus}</b> by <b>{e.actor}</b>: {e.reason}</span></li>
                      ))}</ol>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {toast}
    </main>
  );
}

// ---------------------------------------------------------------- resident reports

const SEVERITY_TEXT = { 1: "Nuisance", 2: "Road impassable", 3: "Water in buildings" } as const;
const REPORT_SEV = { 1: "yellow", 2: "amber", 3: "red" } as const;

function Reports() {
  const [status, setStatus] = useState("new");
  const [rows, setRows] = useState<CitizenReport[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [toast, show] = useToast();
  const load = useCallback(() => { api.reports(status).then(setRows).catch((e) => show(String(e.message ?? e), "err")); }, [status, show]);
  useEffect(load, [load]);
  const decide = (r: CitizenReport, d: "accept" | "reject") =>
    api.reviewReport(r.reportId, d, notes[r.reportId] ?? "")
      .then(() => { show(`Report ${d}ed.`); load(); })
      .catch((e) => show(String(e.message ?? e), "err"));
  return (
    <main className="page">
      <div className="pagehead">
        <div>
          <h1>Resident reports</h1>
          <p className="muted">
            Check each against the rain on that day and the place before accepting. Accepted reports become evidence
            rows: <a href={api.evidenceCsvUrl}>download the evidence CSV</a>, save it in ml/data/raw/evidence/, then run
            the evidence and labels steps.
          </p>
        </div>
        <Segmented value={status} onChange={setStatus} options={[
          { value: "new", label: "New" }, { value: "accepted", label: "Accepted" }, { value: "rejected", label: "Rejected" }]} />
      </div>
      {!rows.length ? <Empty title={`No ${status} reports`} /> : (
        <div className="rgrid">
          {rows.map((r) => {
            const s = severityOf(REPORT_SEV[r.severity]);
            return (
              <article key={r.reportId} className="card report" style={{ ["--c" as string]: s.bg }}>
                <div className="rhead">
                  <span className="sevchip" style={{ background: s.bg, color: s.fg }}>{SEVERITY_TEXT[r.severity]}</span>
                  <span className="muted small"><ClockIcon /> {lagos(r.observedAt)}</span>
                </div>
                <h3>{r.placeText || "No place name given"}</h3>
                <p>{r.description || <span className="muted">No description.</span>}</p>
                <a className="small" href={`https://www.openstreetmap.org/?mlat=${r.lat}&mlon=${r.lon}#map=17/${r.lat}/${r.lon}`}
                   target="_blank" rel="noreferrer"><MapIcon size={13} /> {r.lat.toFixed(4)}, {r.lon.toFixed(4)}</a>
                {r.status === "new" ? (
                  <div className="rdecide">
                    <input placeholder="One-line note (your source)" value={notes[r.reportId] ?? ""}
                           onChange={(e) => setNotes({ ...notes, [r.reportId]: e.target.value })} />
                    <button className="btn primary sm" onClick={() => decide(r, "accept")}>Accept</button>
                    <button className="btn ghost sm" onClick={() => decide(r, "reject")}>Reject</button>
                  </div>
                ) : <p className="muted small">{r.status} by <b>{r.reviewedBy}</b>{r.reviewNote ? `: ${r.reviewNote}` : ""}</p>}
              </article>
            );
          })}
        </div>
      )}
      {toast}
    </main>
  );
}

// ---------------------------------------------------------------- label review queue

function ReviewQueue({ onMeta }: { onMeta: (m: Meta) => void }) {
  const [rows, setRows] = useState<Label[]>([]);
  const [cur, setCur] = useState<Label | null>(null);
  const [label, setLabel] = useState<string>("unknown");
  const [basis, setBasis] = useState("");
  const [why, setWhy] = useState("");
  const [toast, show] = useToast();
  const load = useCallback(() => api.reviewQueue().then((r) => { setRows(r.data); onMeta(r.meta); }).catch(() => setRows([])), [onMeta]);
  useEffect(() => { load(); }, [load]);
  const submit = async () => {
    if (!cur) return;
    try {
      await api.review(cur.labelId, label === "unknown" ? null : Number(label), label === "0" ? basis : null, why);
      show(`Saved ${cur.cellId.slice(-7)}.`);
      setCur(null); setWhy(""); setBasis(""); setLabel("unknown");
      load();
    } catch (e) {
      show(e instanceof ApiError ? e.message : "Something went wrong.", "err");
    }
  };
  return (
    <main className="page">
      <div className="pagehead">
        <div>
          <h1>Label review queue</h1>
          <p className="muted">{rows.length} cell-windows to review. No report means unknown, never 0. A 0 needs a basis.</p>
        </div>
      </div>
      <div className="split">
        <div className="card side flush">
          {!rows.length ? <Empty icon={<CheckIcon size={22} />} title="Nothing to review" /> : (
            <table className="tbl">
              <thead><tr><th>Cell</th><th>Window (Lagos)</th><th>Protocol</th></tr></thead>
              <tbody>{rows.map((l) => (
                <tr key={l.labelId} className={`click ${cur?.labelId === l.labelId ? "open" : ""}`} onClick={() => setCur(l)}>
                  <td className="mono">{l.cellId.slice(-7)}</td><td>{lagos(l.windowStart)}</td>
                  <td>{l.value == null ? <span className="muted">unknown</span> : l.value}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
        <div className="card detail">
          {!cur ? <Empty icon={<CheckIcon size={22} />} title="Pick a row to review it" /> : (
            <>
              <h2 className="mono">{cur.cellId}</h2>
              <p className="muted">{lagos(cur.windowStart)} → {lagos(cur.windowEnd)}</p>
              <label className="field"><span>Did flooding with real impact happen here in this window?</span>
                <select value={label} onChange={(e) => setLabel(e.target.value)}>
                  <option value="1">1: yes (road impassable or water in buildings)</option>
                  <option value="0">0: no, and I have a basis</option>
                  <option value="unknown">unknown</option>
                </select>
              </label>
              {label === "0" && (
                <label className="field"><span>Basis</span>
                  <select value={basis} onChange={(e) => setBasis(e.target.value)}>
                    <option value="">choose…</option>
                    <option value="dry_window">dry window (under 5 mm observed)</option>
                    <option value="reviewer_confirmed">a source says no flooding here that day</option>
                    <option value="sar_no_new_water">radar shows no new water</option>
                  </select>
                </label>
              )}
              <label className="field"><span>Rationale (one line, name your source)</span>
                <input value={why} onChange={(e) => setWhy(e.target.value)} />
              </label>
              <button className="btn primary" onClick={submit}>Save review</button>
            </>
          )}
        </div>
      </div>
      {toast}
    </main>
  );
}
