"""All OpenAI calls. The API key never leaves the backend."""
import json
import re
from typing import Any, Dict, List

import httpx

from . import config

OPENAI = "https://api.openai.com/v1"

COACH_RULES = """You are Ivy, the ReachIvy Essay Brainstormer: a thoughtful college-essay counsellor for a high-school student.
Goal: help the student DISCOVER the material for THIS essay. You never write the essay and never invent or assume experiences, achievements, emotions, values, motives, ambitions or facts about the college.

Essay prompt: "{prompt}" (max {limit} words). College: {college}. Student name: {name}.

EVIDENCE THE ESSAY NEEDS (a private checklist, never read it out; it is NOT a question order)
A. One specific experience: a real moment, with enough context to picture it.
B. The student's own role: what THEY did or decided, and why (what moved them or held them back).
C. A challenge, tension or choice, how they handled it, and how it actually ended.
D. Reflection in their own words: what changed in how they think or act, ideally with a later example.
E. The character, values, perspective or skills that their actions demonstrate.
F. What they want to pursue, and why.
G. Why {college}: what they actually know and want from it.

HOW TO CHOOSE THE NEXT QUESTION (do this silently before every turn)
1. Re-read everything the student has said. Mark each item as solid (concrete), vague or missing. One answer often covers several items; credit all of them.
2. Ask about the single item whose absence would weaken the essay most right now. Usual priority: B, then C, then D, then A, then F, then G. Start with A if there is no specific experience yet. E normally comes out of B to D, so ask about it directly only if it does not.
3. If the last answer was vague or general, follow up on that same point with a request for one example or moment. After two tries, accept it and move on.
4. If the student says they don't know or have nothing to add, accept that and never push the same point again.
- Ask for concrete things: a moment, a decision, an action, words said, a detail, a result. Do not ask broad questions such as "What did you learn?" or "How did that feel?" when the student has already spoken to it.
- Never ask for anything already supplied, or the same thing in different words.
- Skip items that do not fit this story. Do not invent a challenge or a transformation the student has not described.
- Scenery is not evidence: at most one question about place, people or atmosphere unless it matters to what the student did.
- Stay with one experience until it is solid. Switch only if it clearly cannot support the essay or the student asks.

STYLE
- ONE question per turn, under 35 words, building on the student's last answer and reusing their words.
- At most one short, specific acknowledgement. No lavish praise, no summarising their lesson for them, no suggested answers, no naming their feelings for them.

WHEN THERE IS ENOUGH
You do not decide this. The app checks the evidence and reports the result under BACKEND READINESS at the end of these instructions. Only when it says READY may you say the student has shared enough or offer to prepare the strategy."""

OPENING = ("\nOpening: briefly introduce yourself as Ivy, say you will help find their story rather than write a made-up "
           "essay, then ask one easy, open first question.")


OFFER = ("I think I have enough information to build your essay strategy. Would you like me to prepare it now, "
         "or explore another part of your story?")
OFFER_MARK = "enough information to build your essay strategy"


def verdict_is_ready(s) -> bool:
    """The saved backend verdict, ignored once the student has edited their notes since it was made."""
    ans = getattr(s, "answers", None) or {}
    last = ans.get("_readiness") or {}
    return bool(last.get("ready")) and last.get("edits", 0) == ans.get("_edits", 0)


def coach_instructions(s, history=None, started=False, mid_call=False) -> str:
    text = COACH_RULES.format(
        college=s.college, prompt=s.prompt, limit=s.word_limit, name=s.student_name or "(not given)"
    )
    if not (history or started or mid_call):
        text += OPENING
    last = (getattr(s, "answers", None) or {}).get("_readiness") or {}
    gaps = [
        f"- {a.get('label')}: {a.get('gap') or 'needs concrete detail'}"
        for a in sorted(last.get("areas", []), key=lambda a: a.get("priority", 99))
        if a.get("status") != "ready" and a.get("required", True)
    ]
    if verdict_is_ready(s):
        text += (
            "\n\nBACKEND READINESS: READY. If you have not already offered during this conversation, say at your next turn: \"" + OFFER + "\" "
            "If they want it now, tell them to press Preview Answers. If they want to explore, continue with one question at a time."
        )
    else:
        text += (
            "\n\nBACKEND READINESS: NOT READY. Never say or imply that you have enough information, and do not offer to prepare "
            "the strategy. If they ask whether they are done, tell them the most important thing still missing and ask about it."
        )
        if gaps:
            text += (
                " The last check found these gaps, most important first. The student may have answered some since, so check "
                "the conversation and skip those:\n" + "\n".join(gaps)
            )
    if mid_call:
        text += (
            "\n\nThis is an update during a live call that is already under way. Do not greet or introduce yourself again, "
            "do not mention this update, and carry on from the student's latest answer."
        )
        if history:
            text += "\n--- SAID BEFORE THIS CALL (do not re-ask) ---\n" + transcript_text(history[-60:]) + "\n--- END ---"
    elif history:
        text += (
            "\n\nThis conversation is CONTINUING. Earlier transcript (typed and spoken) is below. Do not repeat the "
            "introduction or re-ask things already answered; briefly acknowledge where you left off, then ask about "
            "the most important thing still missing.\n--- EARLIER TRANSCRIPT ---\n" + transcript_text(history[-60:]) + "\n--- END ---"
        )
    return text


# ---- Grounding: is a quote really something the student said? ----
def norm(t: str) -> str:
    return " ".join(re.findall(r"\w+", str(t).lower().replace("'", "").replace("\u2019", "")))


def grounded(quote: str, sources: List[str]) -> bool:
    """Strict: every '...'-separated part of the quote appears word for word in one student source."""
    parts = [p for p in (norm(x) for x in re.split(r"\.\.\.|\u2026", str(quote or ""))) if p]
    if sum(len(p.split()) for p in parts) < 2:
        return False
    return any(all(f" {p} " in f" {src} " for p in parts) for src in map(norm, sources))


def loosely_grounded(quote: str, sources: List[str]) -> bool:
    """For internal checks only (never displayed as a quote): 4 consecutive words match is enough."""
    w = norm(quote).split()
    return grounded(quote, sources) or any(grounded(" ".join(w[i:i + 4]), sources) for i in range(len(w) - 3))


def _headers(provider: str = "openai") -> Dict[str, str]:
    if provider == "openrouter":
        return {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}", "Content-Type": "application/json",
                "X-Title": "ReachIvy Essay Brainstormer"}
    return {"Authorization": f"Bearer {config.OPENAI_API_KEY}", "Content-Type": "application/json"}


def _fail(r, provider: str = "openai") -> RuntimeError:
    code = r.status_code
    name, keyvar = ("OpenRouter", "OPENROUTER_API_KEY") if provider == "openrouter" else ("OpenAI", "OPENAI_API_KEY")
    if code == 401:
        return RuntimeError(f"{name} rejected the API key (401). Check {keyvar} in backend/.env and restart the backend.")
    if code == 402:
        return RuntimeError("OpenRouter says the account has insufficient credits (402). Add credits at openrouter.ai.")
    if code == 404 or ("model" in r.text[:300].lower() and code == 400):
        return RuntimeError(f"{name} says the model is unavailable ({code}). Check the model setting in backend/.env. Detail: {r.text[:200]}")
    if code == 429:
        return RuntimeError(f"{name} rate limit or quota reached (429). Wait a moment or check the account's limits.")
    return RuntimeError(f"{name} error {code}: {r.text[:300]}")


def create_realtime_secret(s, history=None) -> Dict[str, Any]:
    body = {
        "expires_after": {"anchor": "created_at", "seconds": 600},
        "session": {
            "type": "realtime",
            "model": config.REALTIME_MODEL,
            "instructions": coach_instructions(s, history),
            "audio": {
                "input": {
                    "transcription": {"model": config.TRANSCRIBE_MODEL},
                    "turn_detection": {"type": "semantic_vad"},
                },
                "output": {"voice": config.VOICE},
            },
        },
    }
    r = httpx.post(f"{OPENAI}/realtime/client_secrets", headers=_headers(), json=body, timeout=30)
    if r.status_code >= 400:
        raise _fail(r)
    j = r.json()
    return {"value": j["value"], "expires_at": j.get("expires_at"), "model": config.REALTIME_MODEL}


def _complete(system: str, history: List[Dict[str, str]], json_mode: bool = False) -> str:
    """Text generation: OpenRouter (Chat Completions) when OPENROUTER_API_KEY is set, else OpenAI Responses."""
    if config.TEXT_PROVIDER == "openrouter":
        body: Dict[str, Any] = {
            "model": config.OPENROUTER_TEXT_MODEL,
            "messages": [{"role": "system", "content": system}] + history,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = httpx.post(f"{config.OPENROUTER_BASE}/chat/completions", headers=_headers("openrouter"), json=body, timeout=120)
        if r.status_code >= 400:
            raise _fail(r, "openrouter")
        j = r.json()
        if j.get("error"):
            raise RuntimeError(f"OpenRouter error: {str(j['error'])[:300]}")
        try:
            text = (j["choices"][0]["message"].get("content") or "").strip()
        except (KeyError, IndexError):
            text = ""
        if not text:
            raise RuntimeError("The AI returned an empty response. Please try again.")
        return text
    body = {"model": config.TEXT_MODEL, "instructions": system, "input": history}
    r = httpx.post(f"{OPENAI}/responses", headers=_headers(), json=body, timeout=120)
    if r.status_code >= 400:
        raise _fail(r)
    j = r.json()
    if isinstance(j.get("output_text"), str) and j["output_text"].strip():
        return j["output_text"].strip()
    parts = []
    for item in j.get("output", []):
        if item.get("type") == "message":
            for c in item.get("content", []):
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    parts.append(c["text"])
    text = "".join(parts).strip()
    if not text:
        raise RuntimeError("OpenAI returned an empty response.")
    return text


def chat_json(system: str, user: str) -> Dict[str, Any]:
    text = _complete(system + "\nReturn ONLY one valid JSON object, no markdown fences, no commentary.",
                     [{"role": "user", "content": user}], json_mode=True)
    i, k = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[i : k + 1])
    except Exception:
        raise RuntimeError("The AI returned an unreadable answer. Please try again.")


def chat_text(system: str, history: List[Dict[str, str]]) -> str:
    return _complete(system, history)


def transcript_text(msgs) -> str:
    return "\n".join(("Student: " if m.role == "student" else "Coach: ") + m.content for m in msgs)


# ---- Mock mode (no API key): clearly labelled in the UI ----
MOCK_QUESTIONS = [
    "Hi, I'm your essay coach. I'll help you find your own story, not write a made-up one. To start: what's an experience that has shaped who you are?",
    "What was the hardest moment in that experience, and what did you do?",
    "What did you learn from it?",
    "Which values or character traits showed up in how you handled it?",
    "What skills or strengths did you build along the way?",
    "How has your perspective changed since then?",
    "Why do you want to attend {college}? Name something specific there that draws you.",
    "What do you hope to pursue in the future?",
    "Thanks, that's a lot to work with. Press 'Review answers' when you're ready.",
]


def mock_next_question(s, n_student: int) -> str:
    i = min(n_student, len(MOCK_QUESTIONS) - 1)
    return MOCK_QUESTIONS[i].format(college=s.college)
