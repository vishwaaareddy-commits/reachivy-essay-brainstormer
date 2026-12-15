import time
from collections import defaultdict, deque
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import ai, config, voice
from .db import BSession, Message, Outline, SessionLocal, Strategy, init_db

app = FastAPI(title="ReachIvy Essay Brainstormer API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_origin_regex=config.FRONTEND_ORIGIN_REGEX or None,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup():
    init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


_hits: Dict[str, deque] = defaultdict(deque)
_voice_starts: Dict[str, int] = defaultdict(int)


def _check(key: str, limit: int, window: int, msg: str):
    q = _hits[key]
    now = time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, msg)
    q.append(now)


def rate_limit(request: Request):
    """Simple in-memory per-IP limiter for endpoints that cost money."""
    ip = request.client.host if request.client else "x"
    _check("ai:" + ip, config.AI_RPM, 60, "Too many AI requests, please wait a minute.")


def voice_rate_limit(request: Request):
    ip = request.client.host if request.client else "x"
    _check("voice:" + ip, config.VOICE_STARTS_PER_HOUR, 3600, "Voice session limit reached for this hour. You can keep going by typing.")


def load(db: Session, sid: str) -> BSession:
    s = db.get(BSession, sid)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


# ---------- schemas ----------
class SessionIn(BaseModel):
    student_name: str = Field("", max_length=120)
    college: str = Field(..., min_length=1, max_length=200)
    prompt: str = Field(..., min_length=5, max_length=1500)
    word_limit: int = Field(350, ge=50, le=1000)


class MessageIn(BaseModel):
    role: str = Field(..., pattern="^(student|assistant)$")
    content: str = Field(..., min_length=1, max_length=4000)


class AnswersIn(BaseModel):
    answers: Dict[str, Any]


class VoiceIn(BaseModel):
    session_id: str


def serialize(s: BSession) -> dict:
    return {
        "id": s.id,
        "student_name": s.student_name,
        "college": s.college,
        "prompt": s.prompt,
        "word_limit": s.word_limit,
        "answers": {k: v for k, v in (s.answers or {}).items() if not k.startswith("_")},
        "readiness": (s.answers or {}).get("_readiness"),
        "messages": [{"id": m.id, "role": m.role, "content": m.content} for m in s.messages],
        "strategy": s.strategy.data if s.strategy else None,
        "outline": s.outline.data if s.outline else None,
        "mock_mode": config.MOCK_MODE,
        "voice_available": config.VOICE_AVAILABLE,
        "text_provider": config.TEXT_PROVIDER,
    }


@app.get("/api/health")
def health():
    db_ok = True
    try:
        with SessionLocal() as db:
            db.execute(text("select 1"))
    except Exception:
        db_ok = False
    return {"ok": db_ok, "database": db_ok, "mock_mode": config.MOCK_MODE, "voice_available": config.VOICE_AVAILABLE, "text_provider": config.TEXT_PROVIDER}


# ---------- sessions ----------
@app.post("/api/sessions")
def create_session(body: SessionIn, db: Session = Depends(get_db)):
    s = BSession(
        student_name=body.student_name.strip(),
        college=body.college.strip(),
        prompt=body.prompt.strip(),
        word_limit=body.word_limit,
        answers={},
    )
    db.add(s)
    db.commit()
    return serialize(s)


@app.get("/api/sessions/{sid}")
def get_session(sid: str, db: Session = Depends(get_db)):
    return serialize(load(db, sid))


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str, db: Session = Depends(get_db)):
    db.delete(load(db, sid))
    db.commit()
    return {"deleted": True}


@app.post("/api/sessions/{sid}/messages")
def add_message(sid: str, body: MessageIn, db: Session = Depends(get_db)):
    s = load(db, sid)
    if len(s.messages) >= config.MAX_MESSAGES:
        raise HTTPException(409, "Conversation length limit reached. Please review your answers.")
    m = Message(session_id=sid, role=body.role, content=body.content.strip())
    db.add(m)
    db.commit()
    return {"id": m.id, "role": m.role, "content": m.content}


@app.post("/api/sessions/{sid}/chat", dependencies=[Depends(rate_limit)])
def chat(sid: str, db: Session = Depends(get_db)):
    """Typed-fallback: generate the coach's next turn from stored messages."""
    s = load(db, sid)
    if len(s.messages) >= config.MAX_MESSAGES:
        raise HTTPException(409, "Conversation length limit reached. Please review your answers.")
    n_student = sum(1 for m in s.messages if m.role == "student")
    if config.MOCK_MODE:
        text = ai.mock_next_question(s, n_student)
    else:
        hist = [{"role": "user" if m.role == "student" else "assistant", "content": m.content} for m in s.messages]
        if not hist:
            hist = [{"role": "user", "content": "Hi, I'm ready to start."}]
        try:
            text = ai.chat_text(ai.coach_instructions(s), hist)
        except Exception as e:
            raise HTTPException(502, str(e))
    m = Message(session_id=sid, role="assistant", content=text)
    db.add(m)
    db.commit()
    return {"id": m.id, "role": "assistant", "content": text}


@app.websocket("/api/voice/ws")
async def voice_ws(ws: WebSocket):
    """Realtime voice relay: browser <-> this server <-> OpenRouter. The API key never leaves the server."""
    await voice.handle(ws)


@app.post("/api/voice/session", dependencies=[Depends(voice_rate_limit)])
def voice_session(body: VoiceIn, db: Session = Depends(get_db)):
    s = load(db, body.session_id)
    if not config.OPENAI_API_KEY:
        raise HTTPException(503, "The OpenAI WebRTC voice path is not enabled (no OPENAI_API_KEY). Live voice uses the OpenRouter relay at /api/voice/ws.")
    if _voice_starts[s.id] >= config.VOICE_STARTS_PER_SESSION:
        raise HTTPException(429, "Voice reconnect limit reached for this session. You can keep going by typing.")
    _voice_starts[s.id] += 1
    try:
        # Typed and spoken turns share one stored history; a new voice call is primed with it.
        return ai.create_realtime_secret(s, list(s.messages))
    except Exception as e:
        raise HTTPException(502, str(e))


# ---------- answers ----------
@app.patch("/api/sessions/{sid}/answers")
def patch_answers(sid: str, body: AnswersIn, db: Session = Depends(get_db)):
    s = load(db, sid)
    valid = {k for k, _ in config.ANSWER_KEYS}
    merged = dict(s.answers or {})
    for k, v in body.answers.items():
        if k in valid and isinstance(v, str):
            merged[k] = v[:3000]
    s.answers = merged
    db.commit()
    return serialize(s)


def _run_extract(s: BSession) -> Dict[str, str]:
    """Merge the conversation into the eight answer fields (student's own facts only). Does not save."""
    student_msgs = [m for m in s.messages if m.role == "student"]
    if not student_msgs:
        raise HTTPException(400, "No student responses yet.")
    current = {k: (s.answers or {}).get(k, "") for k, _ in config.ANSWER_KEYS}
    if config.MOCK_MODE:
        # Mock: map student replies in order onto empty fields only. Labelled in UI.
        keys = [k for k, _ in config.ANSWER_KEYS]
        ans = {k: (student_msgs[i].content if i < len(student_msgs) else "") for i, k in enumerate(keys)}
        return {k: current[k] or ans.get(k, "") for k in keys}
    sys = (
        "You extract notes from a college-essay coaching conversation between a Coach and a Student. "
        "Return JSON with exactly these string keys: "
        + ", ".join(f"{k} ({d})" for k, d in config.ANSWER_KEYS)
        + ". STRICT RULES: Use ONLY what the STUDENT explicitly said. Coach questions, suggestions and wording are NOT facts about the student. "
        "Do NOT infer, generalise or flatter. If the student did not say it, leave the field an empty string. "
        "Keep the student's concrete details (places, people, numbers, actions, their own words). Write short factual notes, not essay prose, with no gendered pronouns. "
        "'values' = only traits or values the student named, or that are clearly shown by an action they described (state the action). "
        "'skills' = abilities evidenced by something they did. "
        "'perspective' = ONLY if the student explicitly described how their view changed (before versus after); otherwise empty. "
        "'learned' = only what the student said they learned. "
        "'college' = only the reasons the student gave for this college; 'future' = only what they said they want to pursue. "
        "CURRENT NOTES may already exist (some edited by the student). Keep them, and add or update with anything new "
        "from the conversation; never drop the student's edits. Never invent anything."
    )
    cur = "\n".join(f"{k}: {v}" for k, v in current.items() if v) or "(none)"
    try:
        raw = ai.chat_json(sys, f"College: {s.college}\n\nCURRENT NOTES:\n{cur}\n\nCONVERSATION:\n" + ai.transcript_text(s.messages))
    except Exception as e:
        raise HTTPException(502, str(e))
    return {k: str(raw.get(k, "") or current[k])[:3000] for k, _ in config.ANSWER_KEYS}


@app.post("/api/sessions/{sid}/extract", dependencies=[Depends(rate_limit)])
def extract_answers(sid: str, db: Session = Depends(get_db)):
    s = load(db, sid)
    keep = (s.answers or {}).get("_readiness")
    merged = _run_extract(s)
    if not any((v or "").strip() for v in merged.values()):
        raise HTTPException(502, "Could not read any answers from the conversation yet. Keep talking with Ivy, or type your answers in the review step.")
    if keep:
        merged["_readiness"] = keep  # remember the gaps so the coach keeps targeting them
    s.answers = merged
    db.commit()
    return serialize(s)


@app.post("/api/sessions/{sid}/coverage", dependencies=[Depends(rate_limit)])
def coverage(sid: str, db: Session = Depends(get_db)):
    """Which of the eight discovery areas the conversation has actually covered. Not saved."""
    s = load(db, sid)
    if not any(m.role == "student" for m in s.messages):
        return {"covered": 0, "total": len(config.ANSWER_KEYS), "keys": [], "mock_mode": config.MOCK_MODE}
    ans = _run_extract(s)
    keys = [k for k, _ in config.ANSWER_KEYS if (ans.get(k) or "").strip()]
    return {"covered": len(keys), "total": len(config.ANSWER_KEYS), "keys": keys, "mock_mode": config.MOCK_MODE}


# ---------- essay readiness ----------
READINESS_AREAS = [
    ("experience", "A specific life experience",
     "ready only if the student described a specific situation (where/when/who) and what they themselves did"),
    ("challenge", "A meaningful challenge or turning point",
     "ready only if there is a specific difficulty or decision point, with what made it hard"),
    ("learned", "What the student learned",
     "ready only if the student states the lesson in their own words and ties it to what happened"),
    ("character", "Character, values and strengths",
     "ready only if a value or strength is shown by a specific action the student described AND what that action shows; liking something, or a bare adjective, is 'thin' at most"),
    ("perspective", "A change in perspective",
     "ready only if the student explicitly describes how their view changed (before vs after)"),
    ("college", "Why this college",
     "ready only if there are specific reasons (named course, program, people or features), not generic praise"),
    ("future", "Future ambitions",
     "ready only if the student says concretely what they want to pursue and why, not just a vague aim like 'a high-paying job'"),
]


def _assess_readiness(s: BSession) -> dict:
    ans = s.answers or {}
    if config.MOCK_MODE:
        src = {"experience": "experience", "challenge": "challenge", "learned": "learned", "character": "values",
               "perspective": "perspective", "college": "college", "future": "future"}
        areas = []
        for k, label, _ in READINESS_AREAS:
            t = (ans.get(src[k]) or "").strip()
            areas.append({"key": k, "label": label, "status": "ready" if len(t) > 80 else ("thin" if t else "missing"),
                          "evidence": t[:120], "gap": "" if len(t) > 80 else "[MOCK] add more concrete detail", "next_question": ""})
    else:
        sys = (
            "You are a strict college-essay readiness assessor. Judge ONLY from the student's own words and notes below; never credit anything the coach said. "
            "For each of these seven areas return a status: 'ready' (specific, concrete, in the student's own explanation), 'thin' (something is there but vague, generic or one line), or 'missing' (nothing usable). "
            "Be demanding: generic statements ('it gave me a better understanding', 'a high package job', 'I felt connected') are 'thin' at best. "
            "Criteria: " + " | ".join(f"{k}: {d}" for k, _, d in READINESS_AREAS) + ". "
            'Return JSON {"areas":[{"key":string,"status":"ready"|"thin"|"missing","evidence":string (a short quote or paraphrase of what the student said, empty if none),'
            '"gap":string (exactly what concrete detail is missing; empty if ready),"next_question":string (one open, non-leading question that would fill the gap; empty if ready)}]} '
            "with exactly one entry per key, in the order given."
        )
        raw = ai.chat_json(sys, _context(s))
        by = {str(a.get("key")): a for a in raw.get("areas", []) if isinstance(a, dict)}
        areas = []
        for k, label, _ in READINESS_AREAS:
            a = by.get(k, {})
            st = a.get("status") if a.get("status") in ("ready", "thin", "missing") else "missing"
            areas.append({"key": k, "label": label, "status": st, "evidence": str(a.get("evidence", ""))[:300],
                          "gap": str(a.get("gap", ""))[:300], "next_question": str(a.get("next_question", ""))[:300]})
    missing = sum(1 for a in areas if a["status"] == "missing")
    thin = sum(1 for a in areas if a["status"] == "thin")
    return {"ready": missing == 0 and thin <= 1, "areas": areas, "missing": missing, "thin": thin, "mock_mode": config.MOCK_MODE}


@app.post("/api/sessions/{sid}/readiness", dependencies=[Depends(rate_limit)])
def readiness(sid: str, db: Session = Depends(get_db)):
    """Is there enough real material for a strong essay strategy? Saved so the coach can target the gaps."""
    s = load(db, sid)
    try:
        result = _assess_readiness(s)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, str(e))
    merged = dict(s.answers or {})
    merged["_readiness"] = result
    s.answers = merged
    db.commit()
    return result


# ---------- strategy ----------
STRATEGY_LISTS = ("character_and_values", "missing_information", "confirmed_facts", "supported_interpretations")
STRATEGY_KEYS = [
    "strongest_story", "story_depth", "central_theme", "main_message", "confirmed_facts", "supported_interpretations",
    "character_and_values", "college_connection", "future_goals_connection", "missing_information",
]


@app.post("/api/sessions/{sid}/strategy", dependencies=[Depends(rate_limit)])
def make_strategy(sid: str, db: Session = Depends(get_db)):
    s = load(db, sid)
    ans = s.answers or {}
    if not any((ans.get(k) or "").strip() for k, _ in config.ANSWER_KEYS):
        raise HTTPException(400, "Add some answers first.")
    if config.MOCK_MODE:
        data = {
            "strongest_story": ans.get("experience", ""),
            "story_depth": {"level": "thin", "reason": "[MOCK] depth is not assessed in mock mode"},
            "central_theme": "[MOCK] " + (ans.get("learned", "") or "Growth through challenge"),
            "main_message": ans.get("perspective", ""),
            "confirmed_facts": [v for k, _ in config.ANSWER_KEYS if (v := ans.get(k))],
            "supported_interpretations": [],
            "character_and_values": [v for v in [ans.get("values", ""), ans.get("skills", "")] if v],
            "college_connection": ans.get("college", ""),
            "future_goals_connection": ans.get("future", ""),
            "missing_information": [d for k, d in config.ANSWER_KEYS if not ans.get(k)],
        }
    else:
        sys = (
            "You are an honest admissions-essay strategist. You may use ONLY the student's own answers and words below. "
            "Never invent or assume details, motives, feelings, values, names, events or achievements. Keep three things strictly apart:\n"
            "(1) FACTS: things the student explicitly said (paraphrase closely).\n"
            "(2) INTERPRETATIONS: possible meanings that the facts support. Each must be hedged ('may suggest', 'could show') and must cite the exact fact it rests on. "
            "An inferred value, trait or motive is NEVER a fact.\n"
            "(3) MISSING: what is still unknown and needed before the story's significance is established.\n"
            "Return JSON with keys: "
            "strongest_story (string: the most promising experience, described only with stated facts, no claims about its meaning), "
            "story_depth (object {level: 'established' | 'developing' | 'thin', reason: string}; use 'established' ONLY if the student has explained the specific situation, "
            "what they did, what was hard, and what they learned or how they changed, each with concrete detail), "
            "central_theme (string: tentative, start with 'Possible theme:' unless depth is 'established'), "
            "main_message (string: tentative in the same way), "
            "confirmed_facts (array of short strings: only explicit student statements), "
            "supported_interpretations (array of {claim: string, evidence: string}), "
            "character_and_values (array of strings, each 'trait or value: the action or statement from the student that shows it'; only if stated or demonstrated; otherwise leave it out and put it in supported_interpretations), "
            "college_connection (string: only what the student actually said about the college; if little, say exactly what is unknown), "
            "future_goals_connection (string: only what the student actually said), "
            "missing_information (array of specific, answerable questions, ordered by importance). "
            "If a section has nothing real, say so plainly. Do not pad."
        )
        user = _context(s)
        try:
            raw = ai.chat_json(sys, user)
        except Exception as e:
            raise HTTPException(502, str(e))
        data = {k: raw.get(k, [] if k in STRATEGY_LISTS else ({} if k == "story_depth" else "")) for k in STRATEGY_KEYS}
        for k in STRATEGY_LISTS:
            if not isinstance(data[k], list):
                data[k] = [data[k]] if data[k] else []
        if not isinstance(data["story_depth"], dict):
            data["story_depth"] = {"level": "thin", "reason": str(data["story_depth"])}
    if s.strategy:
        s.strategy.data = data
    else:
        s.strategy = Strategy(session_id=sid, data=data)
    db.commit()
    return data


def _context(s: BSession) -> str:
    lines = [f"College: {s.college}", f"Prompt: {s.prompt}", f"Word limit: {s.word_limit}", "Student answers:"]
    for k, d in config.ANSWER_KEYS:
        lines.append(f"- {d}: {(s.answers or {}).get(k) or '(not provided)'}")
    own = [m.content for m in s.messages if m.role == "student" and m.content.strip() and m.content != "\u2026"]
    if own:
        lines.append("\nThe student's own words, in order (ground truth; quote or paraphrase these, never go beyond them):")
        lines.extend(f"> {t[:500]}" for t in own[-40:])
    return "\n".join(lines)


# ---------- outline ----------
def allocate(limit: int) -> List[int]:
    """Scale default section words so they total exactly `limit`."""
    base = [w for _, w in config.SECTIONS]
    if limit == sum(base):
        return base
    scaled = [int(w * limit / sum(base)) for w in base]
    scaled[1] += limit - sum(scaled)  # remainder to the life-experience section
    return scaled


@app.post("/api/sessions/{sid}/outline", dependencies=[Depends(rate_limit)])
def make_outline(sid: str, db: Session = Depends(get_db)):
    s = load(db, sid)
    if not s.strategy:
        raise HTTPException(400, "Generate the strategy first.")
    words = allocate(s.word_limit)
    titles = [t for t, _ in config.SECTIONS]
    if config.MOCK_MODE:
        a = s.answers or {}
        src = [a.get("experience"), a.get("challenge"), a.get("values"), a.get("college"), a.get("future")]
        sections = [
            {
                "discuss": f"[MOCK] Cover: {src[i] or 'add details in the review step'}",
                "details": [src[i]] if src[i] else [],
                "to_gather": [],
                "transition": "Connect to the next section with a sentence about what changed.",
            }
            for i in range(5)
        ]
        flow = "[MOCK] Opening hook, then the experience, then values, then the college, then a reflective close."
    else:
        sys = (
            "You are an admissions-essay coach. Produce an essay OUTLINE (not a written essay) as JSON: "
            '{"sections":[{"discuss":string,"details":[string],"to_gather":[string],"transition":string}, x5],"narrative_flow":string}. '
            "Sections in order: " + ", ".join(titles) + ". Rules for every section: "
            "'discuss' is specific writing guidance tied to THIS student's actual experiences (name the real scene, people, places and actions they described); no generic advice that would fit any student. "
            "'details' are concrete facts copied or closely paraphrased ONLY from the student's own answers and words (empty list if there are none). "
            "'to_gather' lists the specific facts or reflections the student still has to find or decide before writing this section (empty only if nothing is missing). "
            "'transition' is a bridge idea to the next section (for the last section, a closing note). "
            "Section guidance: "
            "Opening: pick the single most vivid real moment the student described as the hook and say how to enter it. "
            "Life experience: lay out what happened in order using the student's own details, mark where the difficulty or turning point sits, and name what the student must still explain (what they did, what was hard, what changed). "
            "Character and values: tie each value to an action the student actually described; if a value is only implied, put it in to_gather as a question ('Was it ...? What did you do that shows it?') instead of asserting it. "
            "College connection: state exactly what the student has said about the college; in to_gather list what must be researched and decided (the specific course or program, named courses, faculty, labs, clubs, and how each connects to the student's story). Do not claim features of the college the student did not mention. "
            "Closing reflection: explore the student's actual ambitions as they stated them; if an ambition is vague (for example 'a high-paying job'), put in to_gather the questions that would make it concrete (what field and role, what draws them to it, what purpose or problem lies behind it, how the experience they described connects). Never repeat a vague phrase as if it were a goal. "
            "Never invent facts, events, numbers, motives or college features. Do not write full essay paragraphs."
        )
        user = _context(s) + "\n\nStrategy: " + str(s.strategy.data)
        try:
            raw = ai.chat_json(sys, user)
        except Exception as e:
            raise HTTPException(502, str(e))
        got = raw.get("sections", [])
        sections = []
        for i in range(5):
            g = got[i] if i < len(got) and isinstance(got[i], dict) else {}
            sections.append({
                "discuss": str(g.get("discuss", "")),
                "details": [str(x) for x in g.get("details", [])][:6],
                "to_gather": [str(x) for x in (g.get("to_gather") or [])][:6],
                "transition": str(g.get("transition", "")),
            })
        flow = str(raw.get("narrative_flow", ""))
    for i, sec in enumerate(sections):
        sec["title"] = titles[i]
        sec["words"] = words[i]
    data = {"sections": sections, "narrative_flow": flow, "total_words": sum(words)}
    assert data["total_words"] == s.word_limit
    if s.outline:
        s.outline.data = data
    else:
        s.outline = Outline(session_id=sid, data=data)
    db.commit()
    return data


class SectionIn(BaseModel):
    title: str = Field("", max_length=120)
    words: int = Field(..., ge=0, le=2000)
    discuss: str = Field("", max_length=3000)
    details: List[str] = Field(default_factory=list, max_length=12)
    to_gather: List[str] = Field(default_factory=list, max_length=12)
    transition: str = Field("", max_length=1500)


class OutlineEdit(BaseModel):
    sections: List[SectionIn] = Field(..., min_length=1, max_length=8)
    narrative_flow: str = Field("", max_length=3000)


@app.put("/api/sessions/{sid}/outline")
def edit_outline(sid: str, body: OutlineEdit, db: Session = Depends(get_db)):
    """Student edits to the structure. Word allocations must still total the limit."""
    s = load(db, sid)
    total = sum(x.words for x in body.sections)
    if total != s.word_limit:
        raise HTTPException(422, f"Word allocations total {total}; they must total {s.word_limit}.")
    data = {"sections": [x.model_dump() for x in body.sections], "narrative_flow": body.narrative_flow, "total_words": total}
    if s.outline:
        s.outline.data = data
    else:
        s.outline = Outline(session_id=sid, data=data)
    db.commit()
    return data
