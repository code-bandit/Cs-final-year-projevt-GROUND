// Shared look: icons, severity colours, segmented controls and a small dialog used instead of window.prompt.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

// ---------------------------------------------------------------- colours

/** Warning colours (the public warning scale). Text colour is chosen for contrast on each. */
export const SEVERITY = {
  yellow: { bg: "#f6c445", fg: "#3b2a00", name: "Yellow" },
  amber: { bg: "#f08a24", fg: "#2b1300", name: "Amber" },
  red: { bg: "#d93838", fg: "#ffffff", name: "Red" },
  any: { bg: "#5b7bb4", fg: "#ffffff", name: "Watch" },
} as const;
export type SeverityKey = keyof typeof SEVERITY;
export const severityOf = (s: string): (typeof SEVERITY)[SeverityKey] =>
  SEVERITY[(s in SEVERITY ? s : "any") as SeverityKey];

// ---------------------------------------------------------------- icons

type IconProps = { size?: number; className?: string };
const svg = (size: number, className: string | undefined, children: ReactNode) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}
       strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">{children}</svg>
);
export const FloodIcon = ({ size = 16, className }: IconProps) => svg(size, className, <>
  <path d="M12 3s5 5.6 5 9.2A5 5 0 0 1 7 12.2C7 8.6 12 3 12 3z" />
  <path d="M2 20c1.7 0 1.7-1 3.3-1s1.7 1 3.4 1 1.6-1 3.3-1 1.7 1 3.3 1 1.7-1 3.4-1 1.6 1 3.3 1" />
</>);
export const HeatIcon = ({ size = 16, className }: IconProps) => svg(size, className, <>
  <circle cx="12" cy="12" r="4" />
  <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
</>);
export const HazardIcon = ({ hazard, size }: { hazard: string; size?: number }) =>
  hazard === "heat" ? <HeatIcon size={size} /> : <FloodIcon size={size} />;
export const MapIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z" /><path d="M9 4v14M15 6v14" />
</>);
export const BellIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0" />
</>);
export const ChatIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
</>);
export const CheckIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <path d="M20 6 9 17l-5-5" />);
export const InboxIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <path d="M22 12h-6l-2 3h-4l-2-3H2" />
  <path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z" />
</>);
export const ClockIcon = ({ size = 14 }: IconProps) => svg(size, undefined, <>
  <circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />
</>);
export const InfoIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" />
</>);
export const LogoutIcon = ({ size = 16 }: IconProps) => svg(size, undefined, <>
  <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="m16 17 5-5-5-5M21 12H9" />
</>);

/** The GROUND mark: a hexagon (an H3 cell) with a rising line. */
export const Logo = ({ size = 28 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
    <defs>
      <linearGradient id="g-logo" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor="#4fd1c5" /><stop offset="1" stopColor="#3b82f6" />
      </linearGradient>
    </defs>
    <path d="M16 2 28.1 9v14L16 30 3.9 23V9z" fill="url(#g-logo)" />
    <path d="M9 20.5c2.2 0 2.2-2 4.4-2s2.2 2 4.4 2 2.2-2 4.4-2" stroke="#fff" strokeWidth="2.2" fill="none" strokeLinecap="round" />
    <path d="M16 8.5s3.4 3.8 3.4 6.2a3.4 3.4 0 0 1-6.8 0c0-2.4 3.4-6.2 3.4-6.2z" fill="#fff" />
  </svg>
);

// ---------------------------------------------------------------- small pieces

/** A chip in the warning's own colour, e.g. a yellow "Flood warning" chip. The colour name is kept for screen readers. */
export function SeverityTag({ hazard, level, severity, size = "md" }:
  { hazard: string; level: string; severity: string; size?: "sm" | "md" }) {
  const s = severityOf(severity);
  const label = `${hazard === "heat" ? "Heat" : "Flood"} ${level === "watch" ? "watch" : "warning"}`;
  return (
    <span className={`sevtag ${size}`} style={{ background: s.bg, color: s.fg }} title={`${label}, ${s.name.toLowerCase()}`}>
      <HazardIcon hazard={hazard} size={size === "sm" ? 13 : 15} />
      {label}
      <span className="sr-only">, {s.name}</span>
    </span>
  );
}

/** A plain severity dot-chip for a warning row ("yellow" → a yellow chip). */
export function SeverityChip({ severity }: { severity: string }) {
  const s = severityOf(severity);
  return <span className="sevchip" style={{ background: s.bg, color: s.fg }}>{s.name}</span>;
}

export function Segmented<T extends string>({ value, options, onChange }:
  { value: T; options: { value: T; label: ReactNode; count?: number }[]; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="tablist">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={value === o.value} className={value === o.value ? "on" : ""}
                onClick={() => onChange(o.value)} type="button">
          {o.label}{o.count != null && <span className="count">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="emptystate">
      <div className="emptyicon">{icon ?? <InboxIcon size={22} />}</div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

// ---------------------------------------------------------------- dialog

export interface Field {
  name: string;
  label: string;
  kind?: "text" | "textarea" | "number";
  required?: boolean;
  placeholder?: string;
}
interface Ask {
  title: string;
  body?: ReactNode;
  fields: Field[];
  confirm?: string;
  danger?: boolean;
}
type AskFn = (a: Ask) => Promise<Record<string, string> | null>;
const DialogContext = createContext<AskFn>(async () => null);
export const useAsk = () => useContext(DialogContext);

/** Provides useAsk(): a promise-based form dialog (Escape or Cancel resolves null). */
export function DialogHost({ children }: { children: ReactNode }) {
  const [ask, setAsk] = useState<(Ask & { done: (v: Record<string, string> | null) => void }) | null>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const first = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const open: AskFn = useCallback((a) => new Promise((done) => { setVals({}); setAsk({ ...a, done }); }), []);
  const close = (v: Record<string, string> | null) => { ask?.done(v); setAsk(null); };
  useEffect(() => {
    if (!ask) return;
    first.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { ask.done(null); setAsk(null); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ask]);
  const missing = ask?.fields.some((f) => f.required && !(vals[f.name] ?? "").trim());
  return (
    <DialogContext.Provider value={open}>
      {children}
      {ask && (
        <div className="scrim" onMouseDown={() => close(null)}>
          <form className="dialog" role="dialog" aria-modal="true" aria-label={ask.title}
                onMouseDown={(e) => e.stopPropagation()}
                onSubmit={(e) => { e.preventDefault(); if (!missing) close(vals); }}>
            <h2>{ask.title}</h2>
            {ask.body && <div className="dialog-body">{ask.body}</div>}
            {ask.fields.map((f, i) => (
              <label key={f.name} className="field">
                <span>{f.label}{f.required && <em> required</em>}</span>
                {f.kind === "textarea" ? (
                  <textarea ref={i === 0 ? first : undefined} rows={3} placeholder={f.placeholder}
                            value={vals[f.name] ?? ""} onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} />
                ) : (
                  <input ref={i === 0 ? first : undefined} type={f.kind === "number" ? "number" : "text"} min={0}
                         placeholder={f.placeholder} value={vals[f.name] ?? ""}
                         onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} />
                )}
              </label>
            ))}
            <div className="dialog-actions">
              <button type="button" className="btn ghost" onClick={() => close(null)}>Cancel</button>
              <button type="submit" className={`btn ${ask.danger ? "danger" : "primary"}`} disabled={missing}>
                {ask.confirm ?? "Save"}
              </button>
            </div>
          </form>
        </div>
      )}
    </DialogContext.Provider>
  );
}

/** A short-lived message in the corner. */
export function useToast(): [ReactNode, (m: string, kind?: "ok" | "err") => void] {
  const [t, setT] = useState<{ m: string; kind: "ok" | "err"; id: number } | null>(null);
  useEffect(() => {
    if (!t) return;
    const h = setTimeout(() => setT(null), 4500);
    return () => clearTimeout(h);
  }, [t]);
  const show = useCallback((m: string, kind: "ok" | "err" = "ok") => setT({ m, kind, id: Date.now() }), []);
  const node = t ? <div key={t.id} className={`toast ${t.kind}`} role="status">{t.kind === "ok" ? <CheckIcon /> : <InfoIcon />}{t.m}</div> : null;
  return [node, show];
}
