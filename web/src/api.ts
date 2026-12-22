// Typed client for the GROUND API (backend/Ground.Api). Every response is { meta, data }.

export interface Meta {
  issueTime: string | null;
  windowStart: string | null;
  windowEnd: string | null;
  modelVersion: string | null;
  dataFreshness: Record<string, { age_hours?: number; status?: string; note?: string }> | null;
  lastSuccessfulRun: string | null;
  experimental: boolean;
  notice: string;
}

export interface Envelope<T> {
  meta: Meta;
  data: T;
}

export interface Driver {
  feature: string;
  text: string;
  contribution: number;
}

export type Level = "Warning" | "Watch" | "No alert" | "Insufficient data";

export type Hazard = "flood" | "heat";

export interface Prediction {
  predictionId: number;
  cellId: string;
  hazard: Hazard;
  issueTime: string;
  windowStart: string;
  windowEnd: string;
  modelVersion: string;
  score: number;
  probability: number | null;
  conformalSet: number[] | null;
  emptySet: boolean;
  category: string;
  level: Level;
  dataFreshness: Record<string, { age_hours?: number; status?: string }>;
  drivers: Driver[];
}

export interface Warning {
  warningId: string;
  cellId: string;
  status: "draft" | "active" | "expired" | "cancelled";
  severity: "yellow" | "amber" | "red";
  probability: number | null;
  conformalSet: number[] | null;
  reason: string;
  replacesWarningId: string | null;
  issuedAt: string | null;
  expiresAt: string;
  reviewedBy: string | null;
  updatedAt: string;
  modelVersion: string;
}

export interface WarningEvent {
  eventId: number;
  fromStatus: string | null;
  toStatus: string;
  actor: string;
  reason: string;
  at: string;
}

export interface Label {
  labelId: number;
  cellId: string;
  windowStart: string;
  windowEnd: string;
  value: number | null;
  negativeBasis: string | null;
  method: string;
  protocolVersion: string;
}

export interface User {
  username: string;
  role: "operator" | "reviewer";
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const body = await r.json();
      msg = body.error ?? msg;
    } catch {
      /* no body */
    }
    throw new ApiError(r.status, msg);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

export interface CitizenReport {
  reportId: string;
  lat: number;
  lon: number;
  placeText: string;
  observedAt: string;
  receivedAt: string;
  severity: 1 | 2 | 3;
  description: string;
  status: "new" | "accepted" | "rejected";
  reviewedBy: string | null;
  reviewNote: string | null;
}

export const api = {
  reports: (status = "new") => call<CitizenReport[]>(`/reports?status=${status}`),
  reviewReport: (id: string, decision: "accept" | "reject", note: string, severity?: number) =>
    call<CitizenReport>(`/reports/${id}/review`, { method: "POST", body: JSON.stringify({ decision, note, severity }) }),
  evidenceCsvUrl: "/api/reports/evidence.csv",
  me: () => call<User>("/auth/me"),
  login: (username: string, password: string) =>
    call<User>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => call<void>("/auth/logout", { method: "POST" }),
  predictions: (hazard: Hazard = "flood") => call<Envelope<Prediction[]>>(`/predictions?hazard=${hazard}`),
  history: (cellId: string, hazard: Hazard = "flood") =>
    call<Envelope<Prediction[]>>(`/cells/${cellId}/predictions?hazard=${hazard}`),
  warnings: (status?: string) => call<Envelope<Warning[]>>(`/warnings${status ? `?status=${status}` : ""}`),
  events: (id: string) => call<Envelope<WarningEvent[]>>(`/warnings/${id}/events`),
  activate: (id: string, reason: string) =>
    call<Envelope<Warning>>(`/warnings/${id}/activate`, { method: "POST", body: JSON.stringify({ reason }) }),
  cancel: (id: string, reason: string) =>
    call<Envelope<Warning>>(`/warnings/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }),
  reviewQueue: () => call<Envelope<Label[]>>("/labels/review-queue"),
  review: (id: number, label: number | null, negativeBasis: string | null, rationale: string) =>
    call<Envelope<Label>>(`/labels/${id}/review`, {
      method: "POST",
      body: JSON.stringify({ label, negativeBasis, rationale }),
    }),
};

export const lagos = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString("en-GB", {
        timeZone: "Africa/Lagos",
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }) + " (Lagos)"
    : "–";

export interface Template {
  templateId: string;
  hazard: string;
  level: string;
  severity: string;
  uncertain: boolean;
  language: "en" | "pcm" | "yo";
  text: string;
  textHash: string;
}

export interface TemplateStatus {
  template: Template;
  status: "approved" | "awaiting review" | "changes requested";
  approvals: { reviewer: string; decision: string; comment: string; at: string }[];
  tests: { tested: number; understood: number; notes: string; recordedBy: string; at: string }[];
  check: { passed: boolean; items: { name: string; ok: boolean; detail: string }[] };
}

export interface RenderedMessage {
  language: string;
  templateId: string;
  status: string;
  text: string | null;
}

export const LANGUAGE_NAME: Record<string, string> = { en: "English", pcm: "Nigerian Pidgin", yo: "Yoruba" };

export const messagesApi = {
  templates: () => call<Envelope<TemplateStatus[]>>("/templates"),
  forWarning: (id: string) => call<Envelope<RenderedMessage[]>>(`/warnings/${id}/messages`),
  review: (id: string, lang: string, decision: "approve" | "changes", comment: string) =>
    call<unknown>(`/templates/${id}/${lang}/review`, { method: "POST", body: JSON.stringify({ decision, comment }) }),
  comprehension: (id: string, lang: string, tested: number, understood: number, notes: string) =>
    call<unknown>(`/templates/${id}/${lang}/comprehension`, {
      method: "POST",
      body: JSON.stringify({ tested, understood, notes }),
    }),
};
