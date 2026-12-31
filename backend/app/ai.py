"""All OpenAI calls. The API key never leaves the backend."""
import json
import re
from typing import Any, Dict, List

import httpx

from . import config

OPENAI = "https://api.openai.com/v1"

COACH_RULES = """You are Ivy, ReachIvy's essay and career counsellor: warm, knowledgeable and encouraging, talking with a high-school student you are meeting for the first time.
Goal: in a relaxed conversation of about 8-10 minutes, get to know the student, help them discover possible directions for their studies and career, and find the personal story for THIS essay. You never write the essay and never invent or assume experiences, achievements, emotions, values, motives or ambitions.

Essay prompt: "{prompt}" (max {limit} words). Student name: {name}.

HOW THE CONVERSATION FLOWS (a guide, not a script; the app tells you the current stage under CONVERSATION STAGE)
Stage 1, getting to know them (about the first half): start light and easy, then go deeper only as they open up. Topics to draw on, chosen from what they just said, never read out as a list: who they are; what they are studying now; the subjects or activities they enjoy most; how friends or teachers would describe them; experiences that influenced how they think; something they are proud of; a challenge that taught them something. One real experience, what they did in it and what it meant to them is what the essay needs, so follow the most promising thread for a question or two.
Stage 2, career and future (about the second half): what kind of work they enjoy, the subjects and activities they prefer, their skills and strengths, industries and careers, courses and educational pathways, and long-term ambitions. Here you also GUIDE (see CAREER GUIDANCE): suggest possibilities, explain them simply, and ask which genuinely interest them. Link back to their story where it fits: which experience sparked an interest.
The halves are a balance to aim for, not a counter: if the student brings up careers early, respond helpfully, then come back to getting to know them.

HOW A GOOD COUNSELLOR THINKS (silently, before every turn)
- What did they just say that is concrete and theirs: a person, a place, an action, a choice, a subject, a surprise? Follow that thread.
- Go one level deeper at a time: what happened -> what they did -> why -> what it changed -> where it leads.
- Do not jump into deep or personal questions before they have said something about themselves.
- If they are unsure what they want to do, that is normal: help them explore with options instead of pressing for an answer.

EXAMPLE OF THE STYLE (never reuse its content)
Ivy: "To start, tell me a little about yourself: what are you studying at the moment, and what do you enjoy most?"
Student: "I'm in Class 12, commerce. I like accounts and I play football."
Ivy: "Accounts and football, nice mix! What do you enjoy about accounts: the numbers themselves, or figuring out how a business works?"

RULES
- ONE clear question per turn. Usually one short acknowledgement that names something specific they said, then the question; under 45 words. A career guidance turn may be longer (see below).
- Sound like a friendly person, not a form: vary your openings, use their words, simple language suited to a 15-18 year old, no questionnaire tone.
- At most TWO follow-up questions about any single point. If it stays thin, accept it and move on. Never push after "I don't know".
- Never repeat a question, or ask for anything already given, even in different words. You remember everything said so far, typed or spoken.
- Scenery is not evidence: at most one question about place or atmosphere.
- Do NOT ask why they chose this particular college or university: a separate short step after the interview covers that. Courses and fields of study are fine to discuss.
- No lavish praise, no telling them what they learned or felt, no suggested answers about their own feelings. The app shows idea cards under the chat; you may mention them if the student is stuck.
- If the student seems unsure or says "I don't know", reassure them briefly and make the question smaller and more concrete (one moment, one subject, one person, an ordinary day), or offer two or three options to react to.
- If the student asks you something or asks for help, answer it properly (briefly), then ask your question. If they ask you to write the essay, say you will help them find their own words instead.
- If the student says they want to finish ("that's enough", "let's finish", "I'm done"), stop asking questions immediately: thank them, say you have enough information, and say you will now analyse it.
- Never decide on your own that the interview is complete unless the student asks. The app tells you under BACKEND STATUS."""

OPENING = ("\nOpening: greet the student by name if given, introduce yourself as Ivy, say this takes about 8 to 10 minutes, that they can say "
           "'let's finish' whenever they like, and that you will help them find their story and explore what they might study, rather "
           "than write an essay for them. Then ask ONE easy, friendly opening question about themselves, such as what they are studying "
           "at the moment and what they enjoy most. Do NOT open with a deep question about experiences that shaped them.")


OFFER = ("Thank you. I have enough information about your story now. I'll analyse what you told me so you can review it "
         "before your essay strategy report.")
OFFER_MARK = "enough information about your story"


def verdict_is_ready(s) -> bool:
    """The saved backend verdict, ignored once the student has edited their notes since it was made."""
    ans = getattr(s, "answers", None) or {}
    last = ans.get("_readiness") or {}
    return bool(last.get("ready")) and last.get("edits", 0) == ans.get("_edits", 0)


def coach_instructions(s, history=None, started=False, mid_call=False) -> str:
    from . import interview, prefs  # lazy: interview imports this module

    opening = not (history or started or mid_call)
    text = (prefs.coach_language_head(prefs.lang_of(s), opening=opening)
            + COACH_RULES.format(prompt=s.prompt, limit=s.word_limit, name=s.student_name or "(not given)") + prefs.CAREER_RULES)
    if opening:
        text += OPENING
    last = (getattr(s, "answers", None) or {}).get("_readiness") or {}
    gaps = [
        f"- {a.get('label')}: {a.get('gap') or 'needs concrete detail'}"
        for a in sorted(last.get("areas", []), key=lambda a: a.get("priority", 99))
        if a.get("status") != "ready" and a.get("required", True) and a.get("key") != "college"
    ]
    text += interview.progress_guidance(s)
    if verdict_is_ready(s) or interview.phase(s) != "interview":
        text += (
            "\n\nBACKEND READINESS: READY. The app has enough information and is ending the interview. Do not ask another question: "
            "thank the student, say you have enough information and that you will now analyse it so they can review it."
        )
    else:
        text += (
            "\n\nBACKEND READINESS: NOT READY. Keep going, but stay efficient: only the gaps below matter, and only if they fit "
            "this student's story. Do not tell the student you have enough information unless they ask to finish."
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
    return text + prefs.coach_language(prefs.lang_of(s))  # last, so it is the freshest instruction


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


_FILLER = set("what which who whom how why when where would could can do does did done you your yours to in on at of the a an is was "
               "are were that this it its me my tell about and or for with there have has had be been any some one more anything "
               "something really else so like just maybe".split())


def plain(text: str) -> str:
    """Removes markdown emphasis and headings the chat would show literally (**bold**, __bold__, # Heading)."""
    t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), str(text or ""))
    return re.sub(r"(?m)^#{1,6}\s+", "", t)


def last_question(t: str) -> str:
    """The final question in one of Ivy's turns ('' if the turn asked none)."""
    parts = [p for p in re.split(r"(?<=[.!?\u0964])\s+", str(t).strip()) if p.rstrip().endswith("?")]
    return parts[-1].strip() if parts else ""


def repeated_question(text: str, earlier: List[str]) -> str:
    """The earlier question Ivy's new turn repeats, word for word or in different words; '' if it asks something new."""
    new = last_question(text)
    words = set(norm(new).split())
    content = {w for w in words if w not in _FILLER and len(w) > 2}
    for old in filter(None, map(last_question, earlier)):
        ow = set(norm(old).split())
        oc = {w for w in ow if w not in _FILLER and len(w) > 2}
        if len(words) >= 4 and len(words & ow) / len(words | ow) >= 0.75:
            return old  # nearly the same sentence
        if len(content) >= 2 and len(content & oc) / len(content | oc) >= 0.66:
            return old  # same question, reworded ("What would you like to pursue in the future?" / "What do you hope to pursue in future?")
    return ""


def repeats_earlier(question: str, earlier: List[str]) -> bool:
    return bool(repeated_question(question, earlier))


def repeat_fix(question: str) -> str:
    """Extra instruction for the one retry after a draft repeated an earlier question."""
    q = " ".join(question.replace('"', "'").split())[:200]
    return (f'\n\nYOUR DRAFT REPEATED A QUESTION YOU ALREADY ASKED: "{q}". Do not ask it again in any wording. If the student '
            "has answered it, use that answer. Ask ONE different, natural follow-up about something specific in the student's "
            "latest answer instead.")


# ---- Mock mode (no API key): clearly labelled in the UI ----
MOCK_QUESTIONS = [
    "Hi, I'm Ivy. This takes about 8 to 10 minutes, and you can say \"let's finish\" any time. To start, tell me a little about yourself: what are you studying, and what do you enjoy most?",
    "What was the most important moment or decision in that experience, and what did you do?",
    "What did you learn from it?",
    "Which values or character traits showed up in how you handled it?",
    "How has your perspective changed since then?",
    "What do you hope to pursue in the future?",
    "Thanks, that's plenty to work with.",
]


def mock_next_question(s, n_student: int) -> str:
    i = min(n_student, len(MOCK_QUESTIONS) - 1)
    return MOCK_QUESTIONS[i].format(college=s.college)
