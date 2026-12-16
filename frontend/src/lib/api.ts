export const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type Msg = { id?: number; role: "student" | "assistant"; content: string };
export type Section = { title: string; words: number; discuss: string; details: string[]; to_gather?: string[]; purpose?: string; transition: string };
export type Outline = { sections: Section[]; narrative_flow: string; total_words: number };
export type Strategy = {
  strongest_story: string; central_theme: string; main_message: string; character_and_values: string[] | string;
  college_connection: string; future_goals_connection: string; missing_information: string[];
  story_depth?: { level: "established" | "developing" | "thin"; reason: string };
  confirmed_facts?: string[]; supported_interpretations?: { claim: string; evidence: string }[];
  why_this_story?: string; scene?: string[]; actions_and_decisions?: string[]; turning_point?: string; outcome?: string;
  reflection?: string; college_research_needed?: string[];
  version?: number; reflection_confirmed?: boolean; college_confirmed?: boolean; future_confirmed?: boolean;
};
export type ReadinessArea = { key: string; label: string; status: "ready" | "thin" | "missing"; evidence: string; gap: string; next_question: string; required?: boolean; priority?: number };
export type Readiness = { ready: boolean; areas: ReadinessArea[]; missing: number; thin: number; next_question?: string };
export type Coverage = { categories: Record<string, "ready" | "thin" | "missing">; ready: boolean; next_gap: string };
export type SessionData = {
  id: string; student_name: string; college: string; prompt: string; word_limit: number;
  answers: Record<string, string>; messages: Msg[]; strategy: Strategy | null; outline: Outline | null; readiness?: Readiness | null; strategy_stale?: boolean; mock_mode: boolean; voice_available: boolean;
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
    throw new Error(`Cannot reach the app server at ${BASE}. The server may be offline or still waking up, the address may be wrong, or the server may not allow this website (CORS). Try again in a minute.`);
  }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  return r.json();
}

export const WS_BASE = BASE.replace(/^http/, "ws");
