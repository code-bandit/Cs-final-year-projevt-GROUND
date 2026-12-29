// The app talks only to the API's /public endpoints (D-030): active warnings, reports, the advisor and the
// two-week outlook (D-033), which comes for every area so the phone never sends its location.

import { request } from "./http";
import type { Outlook, Risk } from "./outlook";

export type Language = "en" | "pcm" | "yo";

export interface PublicWarning {
  warningId: string;
  cellId: string;
  area: string | null;
  hazard: "flood" | "heat";
  severity: "yellow" | "amber" | "red";
  issuedAt: string | null;
  expiresAt: string;
  message: string | null;
  messageStatus: string;
  probability?: number | null;   // the model's chance when the warning was raised, if it had one
  risk?: Risk;                   // resident category (D-043): an operator's warning is at least High
  updatedAt?: string | null;
}

export interface WarningsResponse {
  notice: string;
  language: Language;
  generatedAt: string;
  warnings: PublicWarning[];
}

export interface ReportInput {
  lat: number;
  lon: number;
  observedAt?: string;
  severity: 1 | 2 | 3;
  placeText?: string;
  description?: string;
}

export interface AdvisorAnswer {
  answer: string;
  language: Language;
  sources: { title: string; file: string }[];
  generated: boolean;
  notice: string;
  engine?: "intent" | "search" | "none" | "local" | "claude" | "outlook";
  intent?: string | null;
  area?: string | null;       // the area an outlook answer was about, kept for follow-up questions
  cellId?: string | null;
}

// The web app is served by the same server as the API (under /app, API under /api), so it defaults to its own site.
export const DEFAULT_API = process.env.EXPO_PUBLIC_API_URL ||
  (typeof window !== "undefined" && window.location?.protocol?.startsWith("http") ? `${window.location.origin}/api` : "http://localhost:5080");

async function call<T>(base: string, path: string, init?: RequestInit): Promise<T> {
  // Time limit, plain "busy" message and one retry for reads: see http.ts (load test 29 Dec 2026).
  const r = await request(`${base.replace(/\/$/, "")}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (r.status === 429) throw new Error("Too many requests from this phone. Please try again in an hour.");
  if (!r.ok) throw new Error((r.body as { error?: string }).error ?? `Server error ${r.status}`);
  return r.body as T;
}

export const api = {
  warnings: (base: string, lang: Language) => call<WarningsResponse>(base, `/public/warnings?lang=${lang}`),
  report: (base: string, input: ReportInput) =>
    call<{ reportId: string; message: string }>(base, "/public/reports", { method: "POST", body: JSON.stringify(input) }),
  subscribe: (base: string, token: string, cellId: string, language: Language) =>
    call<{ status: string }>(base, "/public/push/subscribe", { method: "POST", body: JSON.stringify({ token, cellId, language }) }),
  vapid: (base: string) => call<{ publicKey: string }>(base, "/public/push/vapid"),
  subscribeWeb: (base: string, endpoint: string, keys: { p256dh: string; auth: string }, cellId: string, language: Language) =>
    call<{ status: string }>(base, "/public/push/subscribe-web",
      { method: "POST", body: JSON.stringify({ endpoint, keys, cellId, language }) }),
  unsubscribe: (base: string, token: string) =>
    call<{ removed: boolean }>(base, "/public/push/unsubscribe", { method: "POST", body: JSON.stringify({ token }) }),
  outlook: (base: string, lang: Language) => call<Outlook>(base, `/public/outlook?lang=${lang}`),
  /** cellId: the resident's saved area; area: the area the conversation is about (for follow-up questions). */
  ask: (base: string, question: string, language: Language, ctx: { cellId?: string; area?: string } = {}) =>
    call<AdvisorAnswer>(base, "/public/advisor",
      { method: "POST", body: JSON.stringify({ question, language, cellId: ctx.cellId, area: ctx.area }) }),
};

export const lagosTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–";
