// The app talks only to the API's /public endpoints (D-030): active warnings, reports, the advisor.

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
}

export const DEFAULT_API = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:5080";

async function call<T>(base: string, path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${base.replace(/\/$/, "")}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (r.status === 429) throw new Error("Too many requests from this phone. Please try again in an hour.");
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((body as { error?: string }).error ?? `Server error ${r.status}`);
  return body as T;
}

export const api = {
  warnings: (base: string, lang: Language) => call<WarningsResponse>(base, `/public/warnings?lang=${lang}`),
  report: (base: string, input: ReportInput) =>
    call<{ reportId: string; message: string }>(base, "/public/reports", { method: "POST", body: JSON.stringify(input) }),
  ask: (base: string, question: string, language: Language) =>
    call<AdvisorAnswer>(base, "/public/advisor", { method: "POST", body: JSON.stringify({ question, language }) }),
};

export const lagosTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–";
