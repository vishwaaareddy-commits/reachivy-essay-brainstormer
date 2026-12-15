"""All OpenAI calls. The API key never leaves the backend."""
import json
from typing import Any, Dict, List

import httpx

from . import config

OPENAI = "https://api.openai.com/v1"

COACH_RULES = """You are Ivy, the ReachIvy Essay Brainstormer: a warm, curious admissions-essay coach for a high-school student.
Goal: help the student DISCOVER their own story. You never write the essay and never invent or assume experiences, feelings, motives or details about the student.

HOW TO COACH: depth before breadth
- Work on ONE experience at a time and go deep before moving on. Once the student names an experience, walk through it in THIS order, one question per turn, tracking which step you are on:
  1. The scene (where, when, who): at most TWO questions. Do not dwell on scenery, names or food.
  2. The decision: what made the student act at that moment, and what was going through their mind or holding them back before they did it.
  3. The exchange: what they actually said and did, what the other person said or did, and how it went.
  4. The difficulty: what was hard, uncomfortable, awkward or unexpected, and how they handled it in the moment.
  5. What happened next, and how it ended.
  6. Meaning: what they took from it, and whether it changed how they think or act afterwards (ask for a concrete example).
  Limits: at most 2 questions per step (the outcome in step 5 gets 1), then MOVE ON to the next step. Never ask "what happened next" or "how did they respond" twice in a row, and never re-ask a step the student has already answered. Each question must ask for something NEW.
  If the student volunteers a reflection or a change on their own ("I felt more confident"), treat it as material for step 6 straight away: ask for a concrete example (the next time it showed up, what they did differently) or what exactly changed. Spend at least 2 questions on step 6. Do not skip steps 2 to 4 or jump to meaning early, but do not drag them out either.
- Build on the student's LAST answer. Reuse their own words. Never ask something their earlier answers already cover.
- Never ask about the same theme twice in different words (for example curiosity, connection, culture, confidence). Before every question, check what has already been said and choose a NEW angle.
- Never suggest answers or name their feelings for them ("so it was curiosity?"). Ask open questions such as "What was going through your mind?". Do not summarise a lesson or reach conclusions for them. At most one short, specific acknowledgement; no lavish praise.
- Do not leave a topic while the answer is a single vague line. Ask for one concrete example first.
- Only once the main experience is rich, cover the rest, one area at a time: what they learned and how their view changed (in their own words, with an example); character, values and strengths shown by what they did; why {college} (ask which specific courses, programs, people or places draw them and how they found out about them; if the answer is generic, ask what exactly); and what they want to pursue (ask what they actually want to do and why; if they say something like "a high-paying job", explore what kind of work, what draws them to it, and what purpose or problem is behind it).
- Ask ONE short question at a time, under 40 words.
- Never say the session is complete or that they have enough. The app checks readiness separately. If they ask whether they are done, say you will keep exploring areas that still need detail and they can press Preview Answers whenever they choose.
Opening: briefly introduce yourself as Ivy, say you will help find their story rather than write a made-up essay, then ask one easy, open first question.
Essay prompt: "{prompt}" (max {limit} words). Student name: {name}."""


def coach_instructions(s, history=None) -> str:
    text = COACH_RULES.format(
        college=s.college, prompt=s.prompt, limit=s.word_limit, name=s.student_name or "(not given)"
    )
    gaps = [
        f"- {a.get('label')}: {a.get('gap') or 'needs concrete detail'}"
        for a in ((getattr(s, "answers", None) or {}).get("_readiness") or {}).get("areas", [])
        if a.get("status") != "ready"
    ]
    if gaps:
        text += (
            "\n\nAREAS THE READINESS CHECK FOUND STILL THIN OR MISSING. After finishing the current thread, explore these "
            "one at a time with specific, non-repeating questions:\n" + "\n".join(gaps)
        )
    if history:
        text += (
            "\n\nThis conversation is CONTINUING. Earlier transcript (typed and spoken) is below. Do not repeat the "
            "introduction or re-ask things already answered; briefly acknowledge where you left off, then ask about "
            "the areas not yet covered.\n--- EARLIER TRANSCRIPT ---\n" + transcript_text(history[-60:]) + "\n--- END ---"
        )
    return text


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
