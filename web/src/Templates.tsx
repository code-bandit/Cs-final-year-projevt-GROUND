import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, LANGUAGE_NAME, lagos, messagesApi } from "./api";
import type { Meta, RenderedMessage, TemplateStatus, User } from "./api";
import { CheckIcon, ChatIcon, Empty, InfoIcon, Segmented, SeverityTag, severityOf, useAsk, useToast } from "./ui";

const STATUS_CLASS: Record<string, string> = {
  approved: "ok",
  "awaiting review": "wait",
  "changes requested": "bad",
};
const LANG_SHORT: Record<string, string> = { en: "EN", pcm: "PCM", yo: "YO" };

/** Reviewed message templates (§11.4): two fluent reviewers per text, comprehension tests for RQ5.
 *  One card per template, headed by a chip in the warning's colour; one row per language inside. */
export function Templates({ user, onMeta }: { user: User; onMeta: (m: Meta) => void }) {
  const [rows, setRows] = useState<TemplateStatus[]>([]);
  const [lang, setLang] = useState("all");
  const [hazard, setHazard] = useState("all");
  const ask = useAsk();
  const [toast, show] = useToast();
  const load = useCallback(() => messagesApi.templates().then((r) => { setRows(r.data); onMeta(r.meta); }).catch(() => setRows([])), [onMeta]);
  useEffect(() => { load(); }, [load]);
  const counts = useMemo(() => rows.reduce<Record<string, number>>((c, r) => ({ ...c, [r.status]: (c[r.status] ?? 0) + 1 }), {}), [rows]);
  const groups = useMemo(() => {
    const m = new Map<string, TemplateStatus[]>();
    for (const r of rows) {
      if (lang !== "all" && r.template.language !== lang) continue;
      if (hazard !== "all" && r.template.hazard !== hazard) continue;
      m.set(r.template.templateId, [...(m.get(r.template.templateId) ?? []), r]);
    }
    return [...m.values()];
  }, [rows, lang, hazard]);

  const decide = async (t: TemplateStatus, decision: "approve" | "changes") => {
    const v = await ask({
      title: decision === "approve" ? "Approve this text" : "Request changes",
      body: <blockquote className="quote">{t.template.text}</blockquote>,
      fields: [{ name: "comment", label: decision === "approve" ? "Comment" : "What needs changing?", kind: "textarea",
                 required: decision === "changes" }],
      confirm: decision === "approve" ? "Approve" : "Request changes",
      danger: decision === "changes",
    });
    if (!v) return;
    try {
      await messagesApi.review(t.template.templateId, t.template.language, decision, v.comment ?? "");
      show(`Recorded your decision (${LANGUAGE_NAME[t.template.language]}).`);
      load();
    } catch (e) {
      show(e instanceof ApiError ? e.message : "Something went wrong.", "err");
    }
  };

  const test = async (t: TemplateStatus) => {
    const v = await ask({
      title: "Record a comprehension test",
      body: <p className="muted">Read the message to residents and ask them what it tells them to do.</p>,
      fields: [
        { name: "tested", label: "Residents tested", kind: "number", required: true },
        { name: "understood", label: "Understood it correctly", kind: "number", required: true },
        { name: "notes", label: "What was misunderstood, if anything", kind: "textarea" },
      ],
      confirm: "Record test",
    });
    if (!v) return;
    const tested = Number(v.tested), understood = Number(v.understood);
    if (!tested || understood > tested) { show("Understood can't be more than tested.", "err"); return; }
    try {
      await messagesApi.comprehension(t.template.templateId, t.template.language, tested, understood, v.notes ?? "");
      show("Comprehension test recorded.");
      load();
    } catch (e) {
      show(e instanceof ApiError ? e.message : "Something went wrong.", "err");
    }
  };

  return (
    <main className="page">
      <div className="pagehead">
        <div>
          <h1>Warning messages</h1>
          <p className="muted">Every text gets an automatic check first. If it passes, one fluent reviewer's approval makes it usable;
            if not, two reviewers are needed. Editing a text clears its approvals.</p>
        </div>
        <div className="statrow compact">
          <Stat n={counts["approved"] ?? 0} label="approved" tone="ok" />
          <Stat n={counts["awaiting review"] ?? 0} label="awaiting review" tone="wait" />
          <Stat n={counts["changes requested"] ?? 0} label="changes requested" tone="bad" />
        </div>
      </div>
      <div className="toolbar">
        <Segmented value={hazard} onChange={setHazard} options={[
          { value: "all", label: "All hazards" }, { value: "flood", label: "Flood" }, { value: "heat", label: "Heat" }]} />
        <Segmented value={lang} onChange={setLang} options={[
          { value: "all", label: "All languages" }, { value: "en", label: "English" },
          { value: "pcm", label: "Pidgin" }, { value: "yo", label: "Yoruba" }]} />
      </div>
      {!groups.length ? <Empty icon={<ChatIcon size={22} />} title="No message templates match" /> : (
        <div className="tgrid">
          {groups.map((g) => {
            const t0 = g[0].template;
            const sev = severityOf(t0.severity);
            return (
              <section key={t0.templateId} className="tcard" style={{ ["--sev" as string]: sev.bg }}>
                <header>
                  <SeverityTag hazard={t0.hazard} level={t0.level} severity={t0.severity} />
                  {t0.uncertain && <span className="hint">used when the forecast is uncertain</span>}
                </header>
                {g.map((t) => <LangRow key={t.template.language} t={t} user={user} onDecide={decide} onTest={test} />)}
              </section>
            );
          })}
        </div>
      )}
      {toast}
    </main>
  );
}

function LangRow({ t, user, onDecide, onTest }: {
  t: TemplateStatus; user: User;
  onDecide: (t: TemplateStatus, d: "approve" | "changes") => void; onTest: (t: TemplateStatus) => void;
}) {
  const tested = t.tests.reduce((s, x) => s + x.tested, 0);
  const understood = t.tests.reduce((s, x) => s + x.understood, 0);
  return (
    <div className="lrow">
      <div className="lrow-head">
        <span className="lang" title={LANGUAGE_NAME[t.template.language]}>{LANG_SHORT[t.template.language]}</span>
        <span className={`status ${STATUS_CLASS[t.status]}`}>{t.status}</span>
        <span className="muted small">
          {tested ? `${understood}/${tested} understood${tested < 5 ? " · test at least 5" : ""}` : "not tested yet"}
        </span>
      </div>
      <p className="ttext">{t.template.text}</p>
      <AutoCheck c={t.check} />
      {t.approvals.length > 0 && (
        <ul className="reviews">{t.approvals.map((a) => (
          <li key={a.reviewer + a.at}><b>{a.reviewer}</b> {a.decision}{a.comment ? `: “${a.comment}”` : ""} <span className="muted">· {lagos(a.at)}</span></li>
        ))}</ul>
      )}
      {user.role === "reviewer" && (
        <div className="actions">
          <button className="btn primary sm" onClick={() => onDecide(t, "approve")}>Approve</button>
          <button className="btn ghost sm" onClick={() => onDecide(t, "changes")}>Request changes</button>
          <button className="btn ghost sm" onClick={() => onTest(t)}>Record test</button>
        </div>
      )}
    </div>
  );
}

/** The automatic check (D-036): a one-line result, with the list of checks on click. */
function AutoCheck({ c }: { c: TemplateStatus["check"] }) {
  const [open, setOpen] = useState(false);
  const bad = c.items.filter((i) => !i.ok);
  return (
    <div className={`autocheck ${c.passed ? "pass" : "fail"}`}>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>
        {c.passed ? <CheckIcon size={14} /> : <InfoIcon size={14} />}
        {c.passed ? `Automatic check passed (${c.items.length}/${c.items.length}): counts as one approval`
                  : `Automatic check: ${bad.length} problem${bad.length > 1 ? "s" : ""}, so two reviewers are needed`}
        <span className="chev">{open ? "▴" : "▾"}</span>
      </button>
      {(open || !c.passed) && (
        <ul>{(open ? c.items : bad).map((i) => (
          <li key={i.name} className={i.ok ? "ok" : "bad"}><b>{i.name}</b>: {i.detail}</li>
        ))}</ul>
      )}
    </div>
  );
}

export function Stat({ n, label, tone, color }: { n: number; label: string; tone?: string; color?: string }) {
  return (
    <div className={`stat ${tone ?? ""}`} style={color ? { ["--c" as string]: color } : undefined}>
      <span className="n">{n}</span><span className="l">{label}</span>
    </div>
  );
}

/** The message for one warning in each language; unreviewed languages say so instead of showing a draft. */
export function WarningMessages({ warningId }: { warningId: string }) {
  const [rows, setRows] = useState<RenderedMessage[]>([]);
  useEffect(() => { messagesApi.forWarning(warningId).then((r) => setRows(r.data)).catch(() => setRows([])); }, [warningId]);
  return (
    <div className="messages">
      <h4><ChatIcon size={14} /> Message <span className="muted">(not sent to the public in Phase 1)</span></h4>
      {rows.map((m) => (
        <div key={m.language} className="msgline">
          <span className="lang">{LANG_SHORT[m.language] ?? m.language}</span>
          {m.text ?? <span className="muted">Not usable yet: {m.status}.</span>}
        </div>
      ))}
    </div>
  );
}
