import hashlib
import json
import logging
import threading
import time
import uuid
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from fastapi.responses import Response

from . import ai, config, interview, prefs, report as reportlib, report_pdf, voice
from .db import BSession, Message, Outline, SessionLocal, Strategy, init_db

log = logging.getLogger("reachivy.chat")
if not log.handlers:  # uvicorn does not configure app loggers. Logs timings only, never transcript text.
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s [chat] %(message)s", "%H:%M:%S"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False
app = FastAPI(title="ReachIvy Essay Brainstormer API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_origin_regex=config.FRONTEND_ORIGIN_REGEX or None,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],  # lets the browser name the downloaded PDF after the student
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
    language: str = Field(prefs.DEFAULT_LANG, max_length=20)
    voice: str = Field(prefs.DEFAULT_VOICE, max_length=20)


class PrefsIn(BaseModel):
    language: Optional[str] = Field(None, max_length=20)
    voice: Optional[str] = Field(None, max_length=20)


def _valid_prefs(language: Optional[str], voice: Optional[str]) -> Dict[str, str]:
    out = {}
    if language is not None:
        if language not in prefs.LANGUAGES:
            raise HTTPException(422, f"Unsupported language: {language}")
        out["_lang"] = language
    if voice is not None:
        if voice not in prefs.VOICE_IDS:
            raise HTTPException(422, f"Unknown voice: {voice}")
        out["_voice"] = voice
    return out


class MessageIn(BaseModel):
    role: str = Field(..., pattern="^(student|assistant)$")
    content: str = Field(..., min_length=1, max_length=4000)


class AnswersIn(BaseModel):
    answers: Dict[str, Any]


class VoiceIn(BaseModel):
    session_id: str


# Guards read-modify-write of the answers JSON. Held only for the save, never during a model call.
_write_locks: Dict[str, threading.Lock] = defaultdict(threading.Lock)


def _inputs_hash(s: BSession) -> str:
    """Changes when the student says something new or edits their notes."""
    said = [m.content for m in s.messages if m.role == "student" and m.content != "\u2026"]
    return hashlib.sha1(json.dumps([said, (s.answers or {}).get("_edits", 0), config.MOCK_MODE]).encode()).hexdigest()


def serialize(s: BSession) -> dict:
    strategy = s.strategy.data if s.strategy else None
    outline = s.outline.data if s.outline else None
    if outline and strategy and strategy.get("id") and outline.get("strategy_id") != strategy["id"]:
        outline = None  # built from an earlier strategy
    return {
        "id": s.id,
        "student_name": s.student_name,
        "college": s.college,
        "prompt": s.prompt,
        "word_limit": s.word_limit,
        "answers": {k: v for k, v in (s.answers or {}).items() if not k.startswith("_")},
        "readiness": (s.answers or {}).get("_readiness"),
        "interview": interview.state(s),
        "preferences": {"language": prefs.lang_of(s), "voice": prefs.voice_of(s)},
        "analysis": (s.answers or {}).get("_analysis"),
        "report": (s.answers or {}).get("_report"),
        "report_stale": bool((s.answers or {}).get("_report") and (s.answers or {})["_report"].get("seen") != _inputs_hash(s)),
        "messages": [{"id": m.id, "role": m.role, "content": m.content} for m in s.messages],
        "strategy": strategy,
        "strategy_stale": bool(strategy and strategy.get("seen") and strategy["seen"] != _inputs_hash(s)),
        "outline": outline,
        "mock_mode": config.MOCK_MODE,
        "voice_available": config.VOICE_AVAILABLE,
        "voice_status": voice.status(),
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
    return {"ok": db_ok, "database": db_ok, "mock_mode": config.MOCK_MODE, "voice_available": config.VOICE_AVAILABLE,
            "voice_status": voice.status()["state"], "text_provider": config.TEXT_PROVIDER}


# ---------- sessions ----------
@app.post("/api/sessions")
def create_session(body: SessionIn, db: Session = Depends(get_db)):
    s = BSession(
        student_name=body.student_name.strip(),
        college=body.college.strip(),
        prompt=body.prompt.strip(),
        word_limit=body.word_limit,
        answers=_valid_prefs(body.language, body.voice),
    )
    db.add(s)
    db.commit()
    return serialize(s)


@app.get("/api/preferences/options")
def preference_options():
    """Languages (with the support level measured for voice) and the realtime voices that were verified to work."""
    return prefs.options()


@app.patch("/api/sessions/{sid}/preferences")
def set_preferences(sid: str, body: PrefsIn, db: Session = Depends(get_db)):
    """Change language and/or voice at any point. The conversation and answers are kept; the next reply uses the new language."""
    load(db, sid)
    kv = _valid_prefs(body.language, body.voice)
    if kv:
        set_meta(sid, **kv)
    db.expire_all()
    return serialize(load(db, sid))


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
        raise HTTPException(409, "Conversation length limit reached. Press End interview to continue.")
    m = Message(session_id=sid, role=body.role, content=body.content.strip())
    db.add(m)
    db.commit()
    return {"id": m.id, "role": m.role, "content": m.content}


def set_meta(sid: str, **kv) -> None:
    """Save internal (underscore) keys in the answers JSON without touching the student's notes."""
    with SessionLocal() as db, _write_locks[sid]:
        s = load(db, sid)
        s.answers = {**(s.answers or {}), **kv}
        db.commit()


def mark_complete(sid: str, reason: str) -> None:
    """The interview is over: later screens (analysis, report) take it from here. Idempotent."""
    with SessionLocal() as db:
        if interview.phase(load(db, sid)) == "interview":
            set_meta(sid, _phase="analysis", _stop_reason=reason)


class ChatIn(BaseModel):
    focus: str = Field("", max_length=200)  # a tapped suggestion chip: steers Ivy's question, never stored as the student's words


@app.post("/api/sessions/{sid}/chat", dependencies=[Depends(rate_limit)])
def chat(sid: str, body: Optional[ChatIn] = None, db: Session = Depends(get_db)):
    """Typed conversation: generate Ivy's next turn from stored messages (or close the interview)."""
    s = load(db, sid)
    if len(s.messages) >= config.MAX_MESSAGES:
        raise HTTPException(409, "Conversation length limit reached. Press End interview to continue.")
    n_student = interview.turns(s)
    focus = (body.focus if body else "").strip()
    reason = ((s.answers or {}).get("_stop_reason") or "student_request") if interview.phase(s) != "interview" else None
    verdict, text, check = None, "", None
    if not reason and not focus:  # tapping an idea adds no new answer, so there is nothing new to judge
        if config.MOCK_MODE:
            reason = interview.stop_reason(s) or ("enough_information" if n_student >= len(ai.MOCK_QUESTIONS) - 1 else None)
        else:
            # Finishing phrase, turn/time limit, or a verdict already saved as ready: close now, no model call.
            reason = interview.stop_reason(s, ready=ai.verdict_is_ready(s))
            if not reason and n_student >= MIN_TURNS_TO_ASSESS:
                # Speed: the readiness check (~5-8 s) runs alongside Ivy's reply (~3 s) instead of before it.
                check = _pool.submit(_readiness_in_background, sid)
    if reason:
        text = interview.closing_message(reason, prefs.lang_of(s))
    elif config.MOCK_MODE:
        text = f"[MOCK] Let's explore \u201c{focus}\u201d. Is there a real moment of yours that connects to it?" if focus else ai.mock_next_question(s, n_student)
    else:
        hist = [{"role": "user" if m.role == "student" else "assistant", "content": m.content} for m in s.messages]
        if not hist:
            hist = [{"role": "user", "content": "Hi, I'm ready to start."}]
        try:
            earlier = [m.content for m in s.messages if m.role == "assistant"]
            system = ai.coach_instructions(s, started=bool(earlier))
            # Career discovery: the first time the student names a field they want to pursue, Ivy explains it this turn.
            last_said = interview.student_msgs(s)[-1].content if interview.student_msgs(s) else ""
            field = prefs.career_mention(last_said)
            explained = (s.answers or {}).get("_careers") or []
            # In stage 1 only a clear wish ("I'm interested in BCA") gets a guidance turn; a liked subject waits for stage 2.
            if field and field not in explained and not focus and (interview.stage(s) == "career" or prefs.wants_career(last_said, field)):
                system += prefs.career_turn(field)
                set_meta(sid, _careers=[*explained, field])
            if focus:
                system += interview.focus_instructions(focus)
                if hist[-1]["role"] == "assistant":  # the model needs a turn to answer; this one is never saved
                    hist = hist + [{"role": "user", "content": "(The student tapped an idea card. Follow your instructions.)"}]
            t0 = time.time()
            text = ai.chat_text(system, hist)
            repeated = ai.repeated_question(text, earlier)
            if repeated:  # one retry, naming the repeat; a repeated question makes Ivy look like a form
                text = ai.chat_text(system + ai.repeat_fix(repeated), hist)
                if ai.repeated_question(text, earlier):
                    # Still the same question: use the readiness check's suggested next question if it is new.
                    alt = ((s.answers or {}).get("_readiness") or {}).get("next_question") or ""
                    if alt and not ai.repeated_question(alt, earlier):
                        text = alt
                    log.warning("chat %s: retry still repeated an earlier question (%s)", sid[:6], "used readiness question" if text == alt else "kept")
            timing = f"reply {time.time() - t0:.1f}s{' (incl. retry for repeated question)' if repeated else ''}"
            text = ai.plain(text)  # the chat shows plain text: no **bold** markers
        except Exception as e:
            raise HTTPException(502, str(e))
        if check is not None:
            t1 = time.time()
            # Give the check a short grace period after the reply. If it says "ready", the interview closes now and the
            # drafted question is never shown; if it is still running, it finishes in the background and saves its
            # verdict, which the next turn uses.
            try:
                verdict = check.result(timeout=READINESS_GRACE_S)
            except Exception:
                verdict = None
            db.refresh(s)
            reason = interview.stop_reason(s, ready=ai.verdict_is_ready(s))
            if reason:
                text = interview.closing_message(reason, prefs.lang_of(s))
            timing += f", then waited {time.time() - t1:.1f}s for readiness ({'done' if verdict else 'still running'})"
        log.info("chat %s turn %d: %s", sid[:6], n_student, timing)
        if not reason and "enough information" in text.lower():
            text = (verdict or {}).get("next_question") or "Can you tell me about one specific moment from that experience, and what you did?"
    m = Message(session_id=sid, role="assistant", content=text)
    db.add(m)
    db.commit()
    if reason:
        mark_complete(sid, reason)
    return {"id": m.id, "role": "assistant", "content": text, "complete": bool(reason), "reason": reason or None}


class FinishIn(BaseModel):
    reason: str = Field("student_request", pattern="^(student_request|enough_information|turn_limit|time_limit)$")


@app.post("/api/sessions/{sid}/interview/finish")
def finish_interview(sid: str, body: Optional[FinishIn] = None, db: Session = Depends(get_db)):
    """The student ends the interview themselves (button, 'let's finish', or the voice relay saying so)."""
    s = load(db, sid)
    if not interview.student_msgs(s):
        raise HTTPException(400, "Share at least one answer with Ivy first.")
    mark_complete(sid, (body.reason if body else "student_request"))
    db.refresh(s)
    return serialize(s)


@app.post("/api/sessions/{sid}/suggest", dependencies=[Depends(rate_limit)])
def suggest(sid: str, db: Session = Depends(get_db)):
    """Possible themes/angles for the student's latest answer, based only on what they said. Never saved as facts."""
    s = load(db, sid)
    try:
        return interview.make_suggestions(s, config.MOCK_MODE)
    except Exception as e:
        raise HTTPException(502, str(e))


@app.get("/api/voice/preview", dependencies=[Depends(rate_limit)])
async def voice_preview(voice_id: str, lang: str = prefs.DEFAULT_LANG):
    """A short real sample of a voice in a language (generated by the realtime voice once, then cached)."""
    if not config.VOICE_AVAILABLE:
        raise HTTPException(503, voice.FRIENDLY["voice_off"])
    try:
        wav = await voice.preview(voice_id, lang)
    except ValueError:
        raise HTTPException(404, "Unknown voice or language.")
    except voice.VoiceUnavailable as e:  # the provider refused or is busy: say so plainly, and when to try again
        raise HTTPException(503, "Voice samples are temporarily unavailable.", headers={"Retry-After": str(max(1, e.retry_after or 30))})
    except Exception as e:
        log.warning("voice preview %s/%s failed: %s", voice_id, lang, voice.redact(str(e))[:200])
        raise HTTPException(502, "This voice sample couldn't be loaded right now.", headers={"Retry-After": str(voice.PREVIEW_FAIL_PAUSE_S)})
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/voice/status")
def voice_service_status():
    """Can live voice be tried right now? Never opens a realtime session; lists the samples that play regardless."""
    # wait=True: a stale budget figure is refreshed first (one quick key-info read, at most once a minute, 4 s timeout).
    return {**voice.status(wait=True), "cached_previews": voice.cached_previews()}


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
    valid = {k for k, _ in config.ANSWER_KEYS}
    with _write_locks[sid]:
        s = load(db, sid)
        merged = dict(s.answers or {})
        changed = set()
        for k, v in body.answers.items():
            if k in valid and isinstance(v, str):
                if v[:3000] != merged.get(k, ""):
                    changed.add(k)
                merged[k] = v[:3000]
        if changed:
            merged["_edits"] = merged.get("_edits", 0) + 1  # an earlier readiness verdict no longer applies
            merged["_edited"] = sorted(changed | set(merged.get("_edited", [])))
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
    merged = _run_extract(s)
    if not any((v or "").strip() for v in merged.values()):
        raise HTTPException(502, "Could not read any answers from the conversation yet. Keep talking with Ivy, or type your answers in the review step.")
    with _write_locks[sid]:
        db.refresh(s)
        now = s.answers or {}
        merged.update({k: now.get(k, "") for k in now.get("_edited", [])})  # what the student wrote wins
        merged.update({k: v for k, v in now.items() if k.startswith("_")})  # readiness verdict and edit history
        s.answers = merged
        db.commit()
    return serialize(s)


# The eight answer categories -> the readiness area that judges each one.
CATEGORY_AREA = {"experience": "experience", "challenge": "challenge", "learned": "learned", "values": "character",
                 "skills": "character", "perspective": "perspective", "college": "college", "future": "future"}


@app.post("/api/sessions/{sid}/coverage", dependencies=[Depends(rate_limit)])
def coverage(sid: str, db: Session = Depends(get_db)):
    """Evidence strength for the eight categories, taken from the same verdict as the readiness check."""
    s = load(db, sid)
    categories = {k: "missing" for k, _ in config.ANSWER_KEYS}
    ready, next_gap = False, ""
    if any(m.role == "student" for m in s.messages):
        if config.MOCK_MODE:
            categories = {k: "thin" if (v or "").strip() else "missing" for k, v in _run_extract(s).items()}
        else:
            try:
                verdict = _current_readiness(db, s)
            except Exception as e:
                raise HTTPException(502, str(e))
            status = {a["key"]: a["status"] for a in verdict["areas"]}
            categories = {k: status.get(CATEGORY_AREA[k], "missing") for k, _ in config.ANSWER_KEYS}
            ready = verdict["ready"]
            blockers = _blockers(verdict)
            next_gap = blockers[0]["label"] if blockers else ""
    keys = [k for k, v in categories.items() if v == "ready"]
    return {"covered": len(keys), "total": len(config.ANSWER_KEYS), "keys": keys, "categories": categories,
            "ready": ready, "next_gap": next_gap, "mock_mode": config.MOCK_MODE}


# ---------- essay readiness ----------
READINESS_AREAS = [
    ("experience", "A specific experience and your role in it",
     "ready only if there is a specific situation (context) AND what the student themselves did or decided"),
    ("challenge", "A challenge, decision or turning point",
     "ready only if there is a specific difficulty or choice, what made it matter, what the student did about it, and how it ended"),
    ("learned", "Your reflection",
     "ready only if the student states in their own words what they took from it, tied to what happened"),
    ("character", "Character, values and strengths",
     "ready only if a value, perspective or skill is shown by a specific action the student described; liking something, or a bare adjective, is 'thin' at most"),
    ("perspective", "A change in perspective",
     "ready only if the student explicitly describes how their thinking or behaviour changed"),
    ("college", "Why this college",
     "ready if the student gives a specific reason (course, program, people, feature, or a concrete thing they want to do there); "
     "'thin' if generic; 'missing' if they said nothing about the college"),
    ("future", "What you want to pursue",
     "ready only if the student says concretely what they want to study or do and why, not a vague aim like 'a high-paying job'"),
]
# Highest value first: decides which gap is asked about first.
AREA_PRIORITY = ["experience", "challenge", "learned", "perspective", "character", "future", "college"]


def _student_sources(s: BSession) -> List[str]:
    """The student's own words: their turns, plus notes they edited. AI-extracted notes do not count."""
    own = [m.content for m in s.messages if m.role == "student" and m.content.strip() and m.content != "\u2026"]
    notes = [(s.answers or {}).get(k) or "" for k in (s.answers or {}).get("_edited", [])]
    return own + [n for n in notes if n.strip()]


def _gate(areas: List[dict]) -> dict:
    """Which gaps actually block a strong essay. Not every area is needed for every story."""
    by = {a["key"]: a for a in areas}
    for a in areas:
        a["priority"] = AREA_PRIORITY.index(a["key"])
        a["required"] = a["key"] in ("experience", "challenge", "character", "future")
    # Reflection: a stated lesson OR a described change is enough.
    by["learned"]["required"] = by["perspective"]["status"] != "ready"
    by["perspective"]["required"] = False
    # College is collected in a separate short step after the interview, so it never blocks the story interview.
    by["college"]["required"] = False
    blockers = sorted((a for a in areas if a["required"] and a["status"] != "ready"), key=lambda a: a["priority"])
    return {
        "ready": not blockers,
        "areas": areas,
        "missing": sum(1 for a in areas if a["status"] == "missing"),
        "thin": sum(1 for a in areas if a["status"] == "thin"),
        "next_question": blockers[0]["next_question"] if blockers else "",
        "mock_mode": config.MOCK_MODE,
    }


def _blockers(verdict: dict) -> List[dict]:
    return sorted((a for a in verdict["areas"] if a["required"] and a["status"] != "ready"), key=lambda a: a["priority"])


def _assess_readiness(s: BSession, previous: Optional[dict] = None) -> dict:
    ans = s.answers or {}
    if config.MOCK_MODE:
        src = {"experience": "experience", "challenge": "challenge", "learned": "learned", "character": "values",
               "perspective": "perspective", "college": "college", "future": "future"}
        areas = []
        for k, label, _ in READINESS_AREAS:
            t = (ans.get(src[k]) or "").strip()
            areas.append({"key": k, "label": label, "status": "ready" if len(t) > 80 else ("thin" if t else "missing"),
                          "evidence": t[:120], "gap": "" if len(t) > 80 else "[MOCK] add more concrete detail", "next_question": ""})
        return _gate(areas)
    sys = (
        "You are a strict but fair college-essay readiness assessor. Judge ONLY from the student's own words and notes below; "
        "coach questions are never evidence. A filled note is not proof: judge how concrete the content is, wherever it appears "
        "(one answer can support several areas). Do not demand details that would not improve this particular story. "
        "For each area return a status: 'ready' (specific and concrete), 'thin' (something is there but vague or generic), "
        "or 'missing' (nothing usable). Criteria: " + " | ".join(f"{k}: {d}" for k, _, d in READINESS_AREAS) + ". "
        'Return JSON {"areas":[{"key":string,"status":"ready"|"thin"|"missing",'
        '"evidence":string (copied WORD FOR WORD from the student, empty if none),'
        '"gap":string (the exact missing detail, naming their story; empty if ready),'
        '"next_question":string (one short, open, non-leading question about their story that fills the gap without repeating '
        'anything already asked and answered; empty if ready)}]} with exactly one entry per key, in the order given.'
    )
    raw = ai.chat_json(sys, _context(s))
    by = {str(a.get("key")): a for a in raw.get("areas", []) if isinstance(a, dict)}
    if not any(a.get("status") in ("ready", "thin", "missing") for a in by.values()):
        raise RuntimeError("The readiness check returned an unreadable answer. Please try again.")
    sources = _student_sources(s)
    areas = []
    for k, label, _ in READINESS_AREAS:
        a = by.get(k, {})
        st = a.get("status") if a.get("status") in ("ready", "thin", "missing") else "missing"
        evidence, gap, question = (str(a.get(f) or "")[:300] for f in ("evidence", "gap", "next_question"))
        # "ready" must rest on something the student really said.
        if st == "ready" and not ai.loosely_grounded(evidence, sources):
            st = "thin"
            gap = gap or "Ivy could not point to your own words for this. Describe it with a specific example."
            question = question or f"Can you give one specific example for: {label.lower()}?"
        areas.append({"key": k, "label": label, "status": st, "evidence": evidence, "gap": gap, "next_question": question})
    # Saying more never takes away evidence already accepted, so a later check cannot contradict Ivy's offer.
    rank = {"missing": 0, "thin": 1, "ready": 2}
    kept = {a["key"]: a for a in (previous or {}).get("areas", []) if ai.loosely_grounded(a.get("evidence", ""), sources)}
    return _gate([kept[a["key"]] if a["key"] in kept and rank[kept[a["key"]]["status"]] > rank[a["status"]] else a for a in areas])


MIN_TURNS_TO_ASSESS = 3  # fewer student turns than this are never offered as enough in chat or voice
READINESS_GRACE_S = 1.5  # after Ivy's reply is ready, how long a typed turn still waits for the parallel readiness check
_readiness_locks: Dict[str, threading.Lock] = defaultdict(threading.Lock)
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="readiness")


def _readiness_in_background(sid: str) -> Optional[dict]:
    """The readiness check on its own database session, so it can run while Ivy's reply is generated. Saves its verdict."""
    try:
        with SessionLocal() as db:
            return _current_readiness(db, load(db, sid))
    except Exception:
        return None  # the check failing must not stop the conversation


def _current_readiness(db: Session, s: BSession) -> dict:
    """The one readiness verdict used by chat, voice, coverage, Review and strategy. Saved in the answers JSON.

    Reused while the student has neither said anything new nor edited their notes. Once ready, it stays ready until
    they edit their notes: saying more cannot take evidence away, so there is nothing to re-check."""
    with _readiness_locks[s.id]:
        db.refresh(s)
        edits = (s.answers or {}).get("_edits", 0)
        seen = _inputs_hash(s)
        previous = (s.answers or {}).get("_readiness")
        same_notes = bool(previous) and previous.get("edits") == edits
        if previous and (previous.get("seen") == seen or (same_notes and previous.get("ready"))):
            return previous
        result = _assess_readiness(s, previous if same_notes else None)
        result.update(seen=seen, edits=edits)
        with _write_locks[s.id]:
            db.refresh(s)
            s.answers = {**(s.answers or {}), "_readiness": result}
            db.commit()
        return result


def voice_status(sid: str, history) -> dict:
    """After a student turn in a live call: fresh coach instructions (None if too early) and, if the interview should end, why."""
    with SessionLocal() as db:
        s = load(db, sid)
        if interview.phase(s) != "interview":
            return {"instructions": None, "stop": (s.answers or {}).get("_stop_reason") or "student_request"}
        n = interview.turns(s)
        if n < MIN_TURNS_TO_ASSESS:
            return {"instructions": None, "stop": interview.stop_reason(s)}
        try:
            _current_readiness(db, s)
        except Exception:
            db.rollback()  # a failed check must not end or break the call
        db.refresh(s)
        stop = interview.stop_reason(s, ready=ai.verdict_is_ready(s))
        return {"instructions": ai.coach_instructions(s, history, mid_call=True), "stop": stop}


def voice_instructions(sid: str, history) -> Optional[str]:
    return voice_status(sid, history)["instructions"]


@app.post("/api/sessions/{sid}/readiness", dependencies=[Depends(rate_limit)])
def readiness(sid: str, db: Session = Depends(get_db)):
    """Is there enough real material for a strong essay strategy? Saved so the coach can target the gaps."""
    s = load(db, sid)
    try:
        return _current_readiness(db, s)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, str(e))


# ---------- strategy ----------
def _as_list(v) -> list:
    return v if isinstance(v, list) else ([v] if v else [])


def _split(item) -> tuple:
    """A model item {point, quote} (or a bare string) -> (point, quote)."""
    if isinstance(item, dict):
        return str(item.get("point") or "").strip(), str(item.get("quote") or "").strip()
    bare = str(item or "").strip()
    return bare, bare


def _cite(point: str, quote: str) -> str:
    return point if point == quote else f"{point} (you said: \u201c{quote}\u201d)"


def _build_strategy(raw: dict, s: BSession) -> dict:
    """Turn the model's answer into display strings, keeping anything unverifiable out of the facts."""
    sources = _student_sources(s)
    unverified: List[dict] = []

    def said(item) -> str:
        point, quote = _split(item)
        if not point:
            return ""
        if ai.grounded(quote, sources):
            return _cite(point, quote)
        unverified.append({"claim": point, "evidence": "Not matched to your exact words. Please confirm it."})
        return ""

    def many(key) -> List[str]:
        return [x for x in map(said, _as_list(raw.get(key))) if x]

    def text_of(key) -> str:
        return str(raw.get(key) or "").strip()

    scene, actions = many("scene"), many("actions_and_decisions")
    turning, outcome = said(raw.get("turning_point")), said(raw.get("outcome"))

    r = raw.get("reflection") if isinstance(raw.get("reflection"), dict) else {"text": raw.get("reflection")}
    r_text, r_quote = str(r.get("text") or "").strip(), str(r.get("quote") or "").strip()
    reflection_said = bool(r_text) and r.get("source") == "said" and ai.grounded(r_quote, sources)
    if reflection_said:
        reflection = _cite(r_text, r_quote)
    elif r_text:
        reflection = f"Ivy\u2019s inference, not something you said (confirm or correct): {r_text}"
    else:
        reflection = "You have not yet said what this changed for you."

    traits = []
    for t in _as_list(raw.get("character_and_values")):
        if not isinstance(t, dict):
            continue
        trait, quote = str(t.get("trait") or "").strip(), str(t.get("quote") or "").strip()
        if not trait or not ai.grounded(quote, sources):
            continue
        how = str(t.get("explanation") or "").strip()
        named = t.get("source") == "said" and ai.norm(trait) in ai.norm(quote)
        tag = "you named this" if named else "Ivy\u2019s inference"
        traits.append(f"{trait} [{tag}]: {how} Evidence: \u201c{quote}\u201d")

    interpretations = [
        {"claim": str(x.get("claim")), "evidence": str(x.get("evidence") or "")}
        for x in _as_list(raw.get("supported_interpretations")) if isinstance(x, dict) and x.get("claim")
    ]
    facts = many("confirmed_facts")
    college = said(raw.get("college_connection"))
    future = said(raw.get("future_goals_connection"))
    research = [str(x) for x in _as_list(raw.get("college_research_needed"))]
    if not college:
        research.insert(0, f"Find a specific course, program, lab, club or person at {s.college} that connects to your story, "
                           "and decide what you would do there.")

    depth = raw.get("story_depth") if isinstance(raw.get("story_depth"), dict) else {}
    level = depth.get("level") if depth.get("level") in ("established", "developing", "thin") else "thin"
    reason = str(depth.get("reason") or "")
    if level == "established" and not (actions and turning and reflection_said):
        level = "developing"
        reason = "Your actions, the turning point and your own reflection are not all backed by your words yet."
    theme = text_of("central_theme")
    if theme and level != "established" and not theme.lower().startswith("possible theme"):
        theme = "Possible theme: " + theme

    return {
        "strongest_story": text_of("strongest_story"),
        "story_depth": {"level": level, "reason": reason},
        "central_theme": theme,
        "why_this_story": text_of("why_this_story"),
        "main_message": text_of("main_message"),
        "scene": scene,
        "actions_and_decisions": actions,
        "turning_point": turning,
        "outcome": outcome,
        "reflection": reflection,
        "confirmed_facts": facts,
        "supported_interpretations": interpretations + unverified,
        "character_and_values": traits,
        "college_connection": college or f"You have not yet told Ivy anything specific about why {s.college}.",
        "college_research_needed": research,
        "version": 2,
        "reflection_confirmed": reflection_said,
        "college_confirmed": bool(college),
        "future_confirmed": bool(future),
        "future_goals_connection": future or "You have not yet said concretely what you want to pursue.",
        "missing_information": [str(x) for x in _as_list(raw.get("missing_information"))],
    }


STRATEGY_PROMPT = (
    "You are an honest, specific admissions-essay strategist. Build a strategy for THIS student's essay using ONLY their own "
    "answers and words below. Coach questions are never facts. Never invent or assume details, motives, feelings, values, names, "
    "events, outcomes, achievements, ambitions or anything about the college, even if you know it.\n"
    "SPECIFICITY TEST: every sentence must be about this student's story. If it could appear in another student's report, rewrite "
    "it using their people, places, objects, numbers, actions and words, or leave it out.\n"
    "QUOTES: every 'quote' must be copied WORD FOR WORD from one STUDENT message or student-edited note (a short, continuous stretch).\n"
    "SAID vs INFERRED: 'said' means the student stated it; anything you concluded is 'inferred' and must be hedged.\n"
    "A 'point' adds nothing that its quote and context do not support. Use null or an empty array when the student has not said it.\n"
    "If a student-edited note contradicts the conversation, it is their later correction: follow the note.\n"
    "Return JSON with keys: "
    "central_theme (ONE sentence naming the actual experience and what it reveals), "
    "strongest_story (1-2 sentences, stated facts only), "
    "why_this_story (why this experience answers THIS prompt well, referring to specific moments; say honestly if it is weak), "
    "main_message (what a reader should understand about the student, one hedged sentence), "
    "story_depth ({level:'established'|'developing'|'thin', reason}; 'established' only if the situation, their actions, the "
    "difficulty and their own reflection are all concrete), "
    "scene ([{point, quote}]: the setting and factual details they actually shared), "
    "actions_and_decisions ([{point, quote}]: what THEY did or chose, in order), "
    "turning_point ({point, quote} or null), "
    "outcome ({point, quote} or null: what actually happened in the end), "
    "reflection ({text, source:'said'|'inferred', quote}: how this connects to their growth), "
    "character_and_values ([{trait, source:'said'|'inferred', quote, explanation (how that action shows it)}]), "
    "confirmed_facts ([{point, quote}]: other explicit facts that matter), "
    "supported_interpretations ([{claim (hedged), evidence}]), "
    "college_connection ({point, quote} or null: only what the student said about wanting this college or what they would do there), "
    "future_goals_connection ({point, quote} or null), "
    "college_research_needed ([string]: questions for the student to research, tied to their story; do not name courses, "
    "faculty or features they did not mention), "
    "missing_information ([string]: specific follow-up questions about this story that would most strengthen the essay, most "
    "important first; never ask for something already answered)."
)


@app.post("/api/sessions/{sid}/strategy", dependencies=[Depends(rate_limit)])
def make_strategy(sid: str, db: Session = Depends(get_db)):
    s = load(db, sid)
    ans = s.answers or {}
    seen = _inputs_hash(s)  # what this strategy is built from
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
            "version": 2,
            "college_confirmed": bool(ans.get("college")),
            "future_confirmed": bool(ans.get("future")),
        }
    else:
        try:
            gaps = [a["gap"] for a in _blockers(_current_readiness(db, s)) if a["gap"]]
            context = _context(s)
            if gaps:
                context += "\n\nThe readiness check says this is still missing, so do not fill it in:\n- " + "\n- ".join(gaps)
            data = _build_strategy(ai.chat_json(STRATEGY_PROMPT, context), s)
        except Exception as e:
            raise HTTPException(502, str(e))
        data["missing_information"] = list(dict.fromkeys(gaps + data["missing_information"]))
    data.update(id=uuid.uuid4().hex, seen=seen)
    if s.strategy:
        s.strategy.data = data
    else:
        s.strategy = Strategy(session_id=sid, data=data)
    db.commit()
    return data


def _context(s: BSession) -> str:
    lines = [f"College: {s.college}", f"Prompt: {s.prompt}", f"Word limit: {s.word_limit}", "Student answers (notes):"]
    edited = (s.answers or {}).get("_edited", [])
    for k, d in config.ANSWER_KEYS:
        mark = " (edited by the student)" if k in edited else " (AI summary, do not quote)"
        lines.append(f"- {d}{mark}: {(s.answers or {}).get(k) or '(not provided)'}")
    turns = [m for m in s.messages if m.content.strip() and m.content != "\u2026"]
    if turns:
        lines.append("\nConversation in order. STUDENT lines are ground truth. COACH lines only give context for short replies "
                     "and are never facts.")
        # Student turns are kept whole (stored at most 4000 chars): truncating them loses the story's details.
        lines.extend(f"STUDENT: {m.content}" if m.role == "student" else f"COACH: {m.content[:300]}" for m in turns[-120:])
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
                "purpose": "",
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
            "You are an admissions-essay coach. Produce an essay PLAN (never a written essay, no sample sentences) as JSON: "
            '{"sections":[{"purpose":string,"discuss":string,"details":[{"point":string,"quote":string}],"to_gather":[string],'
            '"transition":string}, x5],"narrative_flow":string}. '
            "Sections in order with word budgets: " + ", ".join(f"{t} ({w} words)" for t, w in zip(titles, words)) + ". "
            "'purpose' says what this section does in THIS student's essay. "
            "'discuss' is a suggested narrative direction naming their real moments, people and actions; advice that would fit any "
            "student is forbidden. Scope it to the word budget. "
            "'details' are the evidence to include: 'quote' copied WORD FOR WORD from the student, 'point' adds nothing beyond it "
            "(empty array if there is none). Do not reuse the same detail in several sections without a new reason. "
            "'to_gather' is what is still missing for this section, as specific questions (empty only if nothing is missing). "
            "'transition' bridges to the next section (closing note for the last). "
            "Opening: one real moment as the hook. Life experience: what happened in order, the student's decisions and actions, "
            "the turning point and the actual outcome. Character and values: each tied to an action they described; an implied "
            "value goes in to_gather as a question. College connection: only what the student said about the college and their "
            "goals; list the research still needed and claim no college features they did not mention. "
            "Closing reflection: their own reflection and ambitions; if vague, ask for what would make them concrete. "
            "Never invent facts, events, numbers, motives, ambitions or college features."
        )
        user = (_context(s) + "\n\nStrategy (items marked as inference are not facts): "
                + json.dumps({k: v for k, v in s.strategy.data.items() if k not in ("id", "seen")}, ensure_ascii=False))
        try:
            raw = ai.chat_json(sys, user)
        except Exception as e:
            raise HTTPException(502, str(e))
        got = _as_list(raw.get("sections"))
        sources = _student_sources(s)
        sections = []
        for i in range(5):
            g = got[i] if i < len(got) and isinstance(got[i], dict) else {}
            details, to_gather = [], [str(x) for x in _as_list(g.get("to_gather"))]
            for item in _as_list(g.get("details")):
                point, quote = _split(item)
                if point and ai.grounded(quote, sources):
                    details.append(_cite(point, quote))
                elif point:
                    to_gather.append(f"Confirm before using: {point}")
            if i == 3 and not to_gather and s.strategy.data.get("college_research_needed"):
                to_gather = [str(x) for x in s.strategy.data["college_research_needed"]]
            sections.append({
                "purpose": str(g.get("purpose", "")),
                "discuss": str(g.get("discuss", "")),
                "details": details[:6],
                "to_gather": to_gather[:6],
                "transition": str(g.get("transition", "")),
            })
        flow = str(raw.get("narrative_flow", ""))
    for i, sec in enumerate(sections):
        sec["title"] = titles[i]
        sec["words"] = words[i]
    data = {"sections": sections, "narrative_flow": flow, "total_words": sum(words),
            "strategy_id": s.strategy.data.get("id")}
    assert data["total_words"] == s.word_limit
    if s.outline:
        s.outline.data = data
    else:
        s.outline = Outline(session_id=sid, data=data)
    db.commit()
    return data


class SectionIn(BaseModel):
    title: str = Field("", max_length=120)
    purpose: str = Field("", max_length=1500)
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
    data = {"sections": [x.model_dump() for x in body.sections], "narrative_flow": body.narrative_flow, "total_words": total,
            "strategy_id": (s.outline.data if s.outline else {}).get("strategy_id")}
    if s.outline:
        s.outline.data = data
    else:
        s.outline = Outline(session_id=sid, data=data)
    db.commit()
    return data


# ---------- interview analysis (Stage B) ----------
class AnalysisIn(BaseModel):
    clarification_question: str = Field("", max_length=600)
    clarification_answer: str = Field("", max_length=4000)


CRITICAL_AREAS = ("experience", "challenge", "character")  # university and future goals have their own short step


def _clarification(verdict: Optional[dict]) -> str:
    """The one question worth asking before the report, or ''. Only a missing core of the story qualifies."""
    for a in sorted((verdict or {}).get("areas", []), key=lambda a: a.get("priority", 99)):
        if a.get("key") in CRITICAL_AREAS and a.get("required") and a.get("status") == "missing":
            return a.get("next_question") or f"Can you tell me a bit more about: {a.get('label', 'your experience').lower()}?"
    return ""


@app.post("/api/sessions/{sid}/analysis", dependencies=[Depends(rate_limit)])
def analysis(sid: str, body: Optional[AnalysisIn] = None, db: Session = Depends(get_db)):
    """Analyse the finished interview: notes, summary, strongest theme, gaps. Safe to repeat."""
    s = load(db, sid)
    if body and body.clarification_answer.strip():
        q = body.clarification_question.strip()
        if q:
            db.add(Message(session_id=sid, role="assistant", content=q[:4000]))
        db.add(Message(session_id=sid, role="student", content=body.clarification_answer.strip()[:4000]))
        db.commit()
        db.refresh(s)
    if not interview.student_msgs(s):
        raise HTTPException(400, "No student responses yet.")
    mark_complete(sid, "student_request")  # a no-op if the interview already ended on its own
    extract_answers(sid, db)  # reuses the existing extraction; the student's own edits always win
    db.refresh(s)
    verdict = None
    if not config.MOCK_MODE:
        try:
            verdict = _current_readiness(db, s)
        except Exception:
            db.rollback()
        db.refresh(s)
    prev = (s.answers or {}).get("_analysis") or {}
    asked = int(prev.get("clarifications", 0)) + (1 if body and body.clarification_answer.strip() else 0)
    if config.MOCK_MODE:
        data = reportlib.mock_analysis(s.answers or {})
    else:
        try:
            raw = ai.chat_json(reportlib.ANALYSIS_PROMPT + prefs.output_language(prefs.lang_of(s)), _context(s))
        except Exception as e:
            raise HTTPException(502, str(e))
        data = reportlib.build_analysis(raw, _student_sources(s))
    data["clarifications"] = asked
    data["clarification"] = "" if asked >= 1 else _clarification(verdict)  # at most one, and never again once answered
    # "What still needs clarifying": the assessor's open gaps (college has its own box on the same screen).
    data["missing"] = [a["gap"] for a in (verdict or {}).get("areas", []) if a.get("status") != "ready" and a.get("gap") and a.get("key") != "college"][:5]
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    set_meta(sid, _analysis=data)
    db.refresh(s)
    return serialize(s)


# ---------- essay strategy report (Stage C) ----------
def _report_titles():
    return [t for t, _ in config.SECTIONS]


@app.post("/api/sessions/{sid}/report", dependencies=[Depends(rate_limit)])
def make_report(sid: str, db: Session = Depends(get_db)):
    """Generate (or regenerate) the report from the interview. Builds on the grounded strategy; stored with the session."""
    s = load(db, sid)
    if not interview.student_msgs(s):
        raise HTTPException(400, "No student responses yet.")
    if not any((v or "").strip() for k, v in (s.answers or {}).items() if not k.startswith("_")):
        extract_answers(sid, db)
        db.refresh(s)
    strategy = s.strategy.data if s.strategy else None
    if not strategy or strategy.get("seen") != _inputs_hash(s):
        strategy = make_strategy(sid, db)  # reuse the existing strategy builder (grounding, readiness gaps)
        db.refresh(s)
    titles, words = _report_titles(), allocate(s.word_limit)
    seen, sid_strategy = _inputs_hash(s), strategy.get("id")
    lang_rule = prefs.output_language(prefs.lang_of(s))
    if config.MOCK_MODE:
        data = reportlib.mock_report(s, titles, words, seen, sid_strategy)
        data["career"] = reportlib.mock_career(s)
    else:
        user = (_context(s) + "\n\nStrategy built earlier (items marked as inference are not facts): "
                + json.dumps({k: v for k, v in strategy.items() if k not in ("id", "seen")}, ensure_ascii=False))
        # The career analysis runs alongside the report (no extra waiting); it reads the same interview.
        career_job = _pool.submit(ai.chat_json, reportlib.CAREER_PROMPT + lang_rule, _context(s))
        try:
            raw = ai.chat_json(reportlib.REPORT_PROMPT + reportlib.sections_instruction(titles, words) + lang_rule, user)
        except Exception as e:
            raise HTTPException(502, str(e))
        data = reportlib.build_report(raw, s, _student_sources(s), titles, words, seen, sid_strategy)
        try:
            data["career"] = reportlib.build_career(career_job.result(timeout=120), _student_sources(s))
        except Exception:
            data["career"] = None  # the report never fails because the career part did
    data["language"] = prefs.lang_of(s)
    assert data["total_words"] == s.word_limit
    set_meta(sid, _report=data, _phase="report")
    db.refresh(s)
    return serialize(s)


Line = Annotated[str, Field(max_length=2000)]  # one bullet of the report
Lines = Annotated[List[Line], Field(max_length=12)]


class ReportSectionIn(BaseModel):
    title: str = Field("", max_length=120)
    words: int = Field(..., ge=1, le=2000)
    guidance: str = Field("", max_length=3000)
    details: Lines = Field(default_factory=list)
    to_gather: Lines = Field(default_factory=list)


class ThemeIn(BaseModel):
    title: str = Field("", max_length=200)
    description: str = Field("", max_length=1500)
    strength: str = Field("promising", max_length=40)


class RecommendedIn(BaseModel):
    theme: str = Field("", max_length=500)
    why: str = Field("", max_length=2000)
    story: str = Field("", max_length=2000)
    message: str = Field("", max_length=1000)


class DirectionIn(BaseModel):
    opening: str = Field("", max_length=2000)
    narrative: str = Field("", max_length=2000)
    key_message: str = Field("", max_length=2000)
    college_connection: str = Field("", max_length=2000)
    closing: str = Field("", max_length=2000)


class CareerPathIn(BaseModel):
    name: str = Field("", max_length=80)
    score: int = Field(0, ge=0, le=100)  # the AI's estimate; the screen shows it read-only
    reason: str = Field("", max_length=600)
    evidence: str = Field("", max_length=400)
    basis: str = Field("inferred", pattern="^(said|inferred)$")


class CareerPrimaryIn(BaseModel):
    name: str = Field("", max_length=80)
    said: bool = False
    quote: str = Field("", max_length=400)


class CareerIn(BaseModel):
    status: str = Field("preliminary", pattern="^(insufficient|preliminary|developing|well_supported)$")
    primary: Optional[CareerPrimaryIn] = None
    paths: List[CareerPathIn] = Field(default_factory=list, max_length=6)
    strengths: Lines = Field(default_factory=list)
    develop: Lines = Field(default_factory=list)
    recommended: str = Field("", max_length=1200)
    alternatives: Lines = Field(default_factory=list)
    next_steps: Lines = Field(default_factory=list)
    projects: Lines = Field(default_factory=list)
    to_explore: Lines = Field(default_factory=list)
    note: str = Field("", max_length=400)


class ReportEdit(BaseModel):
    summary: str = Field("", max_length=3000)
    experiences: Lines = Field(default_factory=list)
    lessons: Lines = Field(default_factory=list)
    turning_points: Lines = Field(default_factory=list)
    traits: Lines = Field(default_factory=list)
    values: Lines = Field(default_factory=list)
    skills: Lines = Field(default_factory=list)
    perspectives: Lines = Field(default_factory=list)
    themes: List[ThemeIn] = Field(default_factory=list, max_length=8)
    recommended: RecommendedIn = Field(default_factory=RecommendedIn)
    direction: DirectionIn = Field(default_factory=DirectionIn)
    missing: Lines = Field(default_factory=list)
    improvements: Lines = Field(default_factory=list)
    structure: List[ReportSectionIn] = Field(..., min_length=5, max_length=5)
    recommendations: Lines = Field(default_factory=list)
    career: Optional["CareerIn"] = None


def _stored_report(s: BSession) -> dict:
    r = (s.answers or {}).get("_report")
    if not r:
        raise HTTPException(404, "No report yet. Generate it first.")
    return r


@app.get("/api/sessions/{sid}/report")
def get_report(sid: str, db: Session = Depends(get_db)):
    return _stored_report(load(db, sid))


@app.put("/api/sessions/{sid}/report")
def edit_report(sid: str, body: ReportEdit, db: Session = Depends(get_db)):
    """Student edits to the report. Section words must still total the word limit. Edits survive refreshes and are what the PDF shows."""
    s = load(db, sid)
    old = _stored_report(s)
    total = sum(x.words for x in body.structure)
    if total != s.word_limit:
        raise HTTPException(422, f"Word allocations total {total}; they must total {s.word_limit}.")
    clean = lambda xs: [x.strip() for x in xs if x.strip()]
    sent = body.model_dump(exclude_unset=True)  # anything the client does not send keeps its stored value
    new = {**old, **sent, "total_words": total, "edited": True}
    new["structure"] = [{**x.model_dump(), "details": clean(x.details), "to_gather": clean(x.to_gather)} for x in body.structure]
    if "themes" in sent:
        new["themes"] = [x.model_dump() for x in body.themes if x.title.strip()]
    for k in ("recommended", "direction"):
        if k in sent:
            new[k] = {**(old.get(k) or {}), **sent[k]}
    for k in ("experiences", "lessons", "turning_points", "traits", "values", "skills", "perspectives", "missing", "improvements", "recommendations"):
        new[k] = clean(new.get(k) or [])
    if sent.get("career") is None:
        new["career"] = old.get("career")  # never wiped by a client that does not send it
    else:
        c = sent["career"]
        for k in ("strengths", "develop", "alternatives", "next_steps", "projects", "to_explore"):
            c[k] = clean(c.get(k) or [])
        c["paths"] = [p for p in c.get("paths") or [] if str(p.get("name") or "").strip()]
        new["career"] = c
    new["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    set_meta(sid, _report=new)
    return new


@app.get("/api/sessions/{sid}/report.pdf")
def report_pdf_download(sid: str, db: Session = Depends(get_db)):
    """The stored report (including the student's edits) rendered as a real text PDF."""
    r = _stored_report(load(db, sid))
    try:
        pdf = report_pdf.render(r)
    except Exception as e:
        raise HTTPException(500, f"Could not build the PDF: {type(e).__name__}")
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": report_pdf.disposition(r), "Cache-Control": "no-store"})
