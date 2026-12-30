/**
 * The API address. NEXT_PUBLIC_API_URL wins (deployments). Otherwise the API is on port 8000 of the same host the page
 * came from, so the app also works when opened as 127.0.0.1, [::1] or this computer's network address, not only localhost.
 */
function apiBase(): string {
  const set = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\/+$/, "");
  if (set) return set;
  if (typeof window !== "undefined" && window.location.hostname) {
    const { protocol, hostname } = window.location;
    return `${protocol === "https:" ? "https:" : "http:"}//${hostname.includes(":") ? `[${hostname}]` : hostname}:8000`;
  }
  return "http://localhost:8000";
}
export const BASE = apiBase();

/** A network-level failure (no HTTP response at all): offline server, wrong address, or CORS. */
export class Unreachable extends Error {}
const unreachable = () => {
  const page = typeof window !== "undefined" ? window.location.origin : "this page";
  return new Unreachable(
    `Cannot reach the ReachIvy server at ${BASE} (this page: ${page}). Check that the backend is running (npm run backend). ` +
    `If you opened the app from another device, start it with npm run dev:lan.`
  );
};

export type Msg = { id?: number; role: "student" | "assistant"; content: string; complete?: boolean; reason?: string | null };

export type InterviewState = { phase: "interview" | "analysis" | "report"; turns: number; target_turns: number; max_turns: number; complete: boolean; reason?: string | null };
export type Suggestions = { lead: string; options: string[]; detail_tip: string; unsure: boolean };
export type Item = { text: string; said: boolean; quote: string; title?: string };
export type Analysis = {
  summary: string; experiences: Item[]; lessons: Item[]; traits: Item[]; perspectives: Item[];
  stories?: Item[]; values?: Item[]; skills?: Item[]; themes?: { title: string; why: string }[]; future?: Item | null;
  strongest_theme: string; theme_reason: string; missing: string[]; clarification: string; clarifications: number;
};
export type ReportSection = { title: string; words: number; guidance: string; details: string[]; to_gather: string[] };
export type Theme = { title: string; description: string; strength: string };
export type Direction = { opening: string; narrative: string; key_message: string; college_connection: string; closing: string };
export type Report = {
  id: string; generated_at: string; updated_at?: string; edited: boolean; total_words: number;
  profile: { student_name: string; college: string; prompt: string; word_limit: number };
  summary: string; experiences: string[]; lessons: string[]; turning_points: string[]; traits: string[];
  values?: string[]; skills?: string[]; perspectives?: string[]; direction?: Partial<Direction>; allocation_reason?: string;
  themes: Theme[]; recommended: { theme: string; why: string; story?: string; message?: string };
  missing: string[]; improvements: string[]; structure: ReportSection[]; recommendations: string[];
};
export type SessionData = {
  id: string; student_name: string; college: string; prompt: string; word_limit: number;
  answers: Record<string, string>; messages: Msg[]; mock_mode: boolean; voice_available: boolean;
  interview: InterviewState; analysis: Analysis | null; report: Report | null; report_stale?: boolean;
};

export const ANSWER_FIELDS: [string, string][] = [
  ["experience", "Important life experience"],
  ["challenge", "Challenge or turning point"],
  ["learned", "What you learned"],
  ["values", "Character and personal values"],
  ["skills", "Skills and strengths"],
  ["perspective", "How your perspective changed"],
  ["college", "Why this college"],
  ["future", "What you want to pursue"],
];

export type Health = { ok: boolean; database: boolean; mock_mode: boolean; voice_available: boolean };

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`${BASE}${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw unreachable();
  }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new HttpError(msg, r.status);
  }
  return r.json();
}

export class HttpError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export const WS_BASE = BASE.replace(/^http/, "ws");

/** Downloads the stored report as a PDF generated on the server (real text, not a screenshot of the page). */
export async function downloadReportPdf(sid: string): Promise<string> {
  let r: Response;
  try { r = await fetch(`${BASE}/api/sessions/${sid}/report.pdf`); }
  catch { throw unreachable(); }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch {}
    throw new Error(msg);
  }
  const cd = r.headers.get("Content-Disposition") || "";
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(cd)?.[1];
  let name = /filename="([^"]+)"/.exec(cd)?.[1] || "ReachIvy-Essay-Strategy.pdf";
  if (utf8) { try { name = decodeURIComponent(utf8); } catch {} }
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return name;
}
