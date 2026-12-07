import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, LANGUAGE_NAME, lagos, messagesApi } from "./api";
import type { Meta, RenderedMessage, TemplateStatus, User } from "./api";

const STATUS_CLASS: Record<string, string> = {
  approved: "ok",
  "awaiting review": "wait",
  "changes requested": "bad",
};

/** Reviewed message templates (§11.4): two fluent reviewers per text, comprehension tests for RQ5. */
export function Templates({ user, onMeta }: { user: User; onMeta: (m: Meta) => void }) {
  const [rows, setRows] = useState<TemplateStatus[]>([]);
  const [lang, setLang] = useState("all");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => messagesApi.templates().then((r) => { setRows(r.data); onMeta(r.meta); }), [onMeta]);
  useEffect(() => { load(); }, [load]);
  const shown = useMemo(() => rows.filter((r) => lang === "all" || r.template.language === lang), [rows, lang]);
  const counts = useMemo(() => rows.reduce<Record<string, number>>((c, r) => ({ ...c, [r.status]: (c[r.status] ?? 0) + 1 }), {}), [rows]);

  const decide = async (t: TemplateStatus, decision: "approve" | "changes") => {
    const comment = decision === "changes"
      ? window.prompt("What needs changing? (required)") ?? ""
      : window.prompt("Optional comment:") ?? "";
    if (decision === "changes" && !comment.trim()) return;
    try {
      await messagesApi.review(t.template.templateId, t.template.language, decision, comment);
      setMsg(`Recorded your decision on ${t.template.templateId} (${LANGUAGE_NAME[t.template.language]}).`);
      load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  };

  const test = async (t: TemplateStatus) => {
    const tested = Number(window.prompt("How many residents were tested?") ?? "");
    const understood = Number(window.prompt("How many understood the message correctly?") ?? "");
    if (!tested) return;
    const notes = window.prompt("Notes (what was misunderstood, if anything):") ?? "";
    try {
      await messagesApi.comprehension(t.template.templateId, t.template.language, tested, understood, notes);
      setMsg("Comprehension test recorded.");
      load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  };

  return (
    <main className="single">
      <div className="sortbar">
        Language{" "}
        <select value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="all">all</option><option value="en">English</option>
          <option value="pcm">Nigerian Pidgin</option><option value="yo">Yoruba</option>
        </select>
        <span className="muted">
          {counts["approved"] ?? 0} approved · {counts["awaiting review"] ?? 0} awaiting review · {counts["changes requested"] ?? 0} changes requested.
          A text is usable only after two different fluent reviewers approve it; editing it voids the approvals.
        </span>
        {msg && <span className="note">{msg}</span>}
      </div>
      <table>
        <thead><tr><th>Template</th><th>Language</th><th>Text</th><th>Status</th><th>Reviews</th><th>Comprehension</th><th /></tr></thead>
        <tbody>
          {shown.map((t) => {
            const tested = t.tests.reduce((s, x) => s + x.tested, 0);
            const understood = t.tests.reduce((s, x) => s + x.understood, 0);
            return (
              <tr key={t.template.templateId + t.template.language} className="static">
                <td className="mono">{t.template.templateId}{t.template.uncertain ? " (uncertain)" : ""}</td>
                <td>{LANGUAGE_NAME[t.template.language]}</td>
                <td className="template-text">{t.template.text}</td>
                <td><span className={`status ${STATUS_CLASS[t.status]}`}>{t.status}</span></td>
                <td className="muted">{t.approvals.map((a) => (
                  <div key={a.reviewer + a.at}>{a.reviewer}: {a.decision}{a.comment ? `: ${a.comment}` : ""} ({lagos(a.at)})</div>
                ))}</td>
                <td className="muted">{tested ? `${understood}/${tested} understood${tested < 5 ? " (test at least 5)" : ""}` : "not tested"}</td>
                <td>
                  {user.role === "reviewer" && <>
                    <button onClick={() => decide(t, "approve")}>Approve</button>
                    <button className="secondary" onClick={() => decide(t, "changes")}>Request changes</button>
                    <button className="secondary" onClick={() => test(t)}>Record test</button>
                  </>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </main>
  );
}

/** The message for one warning in each language; unreviewed languages say so instead of showing a draft. */
export function WarningMessages({ warningId }: { warningId: string }) {
  const [rows, setRows] = useState<RenderedMessage[]>([]);
  useEffect(() => { messagesApi.forWarning(warningId).then((r) => setRows(r.data)); }, [warningId]);
  return (
    <div className="messages">
      <strong>Message (not sent to the public in Phase 1)</strong>
      {rows.map((m) => (
        <div key={m.language}>
          <b>{LANGUAGE_NAME[m.language]}:</b>{" "}
          {m.text ?? <span className="muted">not usable yet: {m.status} ({m.templateId})</span>}
        </div>
      ))}
    </div>
  );
}
