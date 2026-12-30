"""Realtime voice relay: browser <-> FastAPI <-> OpenRouter Realtime (alpha) WebSocket.

Browser -> server: binary frames = mic audio (PCM16 mono 24 kHz); JSON text frames: {"type":"text","text":...} |
{"type":"focus","text":...} (a tapped idea chip) | {"type":"commit"} | {"type":"end"}.
Server -> browser: binary frames = coach audio (PCM16 24 kHz); JSON: ready, activity, clear, student_pending,
student_final, student_drop, coach, error, limit, closed.

gpt-realtime-2.1 on OpenRouter rejects input transcription, so each student turn's audio is captured here and
transcribed separately with OpenRouter's speech-to-text endpoint. Coach text comes from the model's own transcript events.
"""
import asyncio
import array
import base64
import inspect
import io
import json
import logging
import math
import re
import time
import wave
from collections import deque
from typing import Optional

import httpx
import websockets
from fastapi import HTTPException, WebSocket

from . import ai, config, interview
from .db import BSession, Message, SessionLocal

log = logging.getLogger("voice")
if not log.handlers:  # uvicorn does not configure app loggers; log stages to stderr. Never logs keys or transcript text.
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s [voice] %(message)s", "%H:%M:%S"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False


def _peak(pcm: bytes) -> int:
    n = len(pcm) // 2
    if not n:
        return 0
    a = array.array("h")
    a.frombytes(pcm[: n * 2])
    return max(abs(x) for x in a)


def _rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if not n:
        return 0.0
    a = array.array("h")
    a.frombytes(pcm[: n * 2])
    return math.sqrt(sum(x * x for x in a) / n)
SR = 24000
PLACEHOLDER = "…"


# ---------- small sync helpers (run in threads) ----------
def _load(sid: str):
    with SessionLocal() as db:
        s = db.get(BSession, sid)
        if not s:
            return None, []
        return s, list(s.messages)


def _save(sid: str, role: str, content: str) -> Optional[int]:
    with SessionLocal() as db:
        if db.query(Message).filter(Message.session_id == sid).count() >= config.MAX_MESSAGES:
            return None
        m = Message(session_id=sid, role=role, content=content[:4000])
        db.add(m)
        db.commit()
        return m.id


def _update(mid: int, content: str) -> None:
    with SessionLocal() as db:
        m = db.get(Message, mid)
        if m:
            m.content = content[:4000]
            db.commit()


def _delete(mid: int) -> None:
    with SessionLocal() as db:
        m = db.get(Message, mid)
        if m:
            db.delete(m)
            db.commit()


def _loud(pcm: bytes) -> bool:
    """Ignore clips shorter than 0.3 s or essentially silent."""
    if len(pcm) // 2 < SR * 0.3:
        return False
    return _rms(pcm) > 120


def _stt(pcm: bytes) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    r = httpx.post(
        f"{config.OPENROUTER_BASE}/audio/transcriptions",
        headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
        files={"file": ("turn.wav", buf.getvalue(), "audio/wav")},
        data={"model": config.OPENROUTER_STT_MODEL},
        timeout=45,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"stt {r.status_code}")
    return (r.json().get("text") or "").strip()


# ---------- upstream connection ----------
async def _connect():
    kw = "additional_headers" if "additional_headers" in inspect.signature(websockets.connect).parameters else "extra_headers"
    url = f"{config.OPENROUTER_REALTIME_URL}?model={config.OPENROUTER_REALTIME_MODEL}"
    last = "unknown"
    for attempt in range(3):
        try:
            return await websockets.connect(
                url, **{kw: {"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"}}, max_size=None, open_timeout=12
            )
        except Exception as e:  # the alpha endpoint occasionally 503s or times out: retry
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status == 402:
                raise RuntimeError("Your OpenRouter balance is too low to open a realtime session (about $1 is needed).")
            if status == 403:
                raise RuntimeError("This OpenRouter key does not have access to the Realtime (alpha) API (403).")
            if status == 429:
                raise RuntimeError("OpenRouter realtime session limit reached (429). Wait a minute and reconnect.")
            last = f"{type(e).__name__}{f' {status}' if status else ''}"
            await asyncio.sleep(1.5)
    raise RuntimeError(f"Could not reach OpenRouter's realtime service ({last}). Try again, or continue by typing.")


def _origin_ok(ws: WebSocket) -> bool:
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if origin in config.ALLOWED_ORIGINS:
        return True
    return bool(config.FRONTEND_ORIGIN_REGEX and re.match(config.FRONTEND_ORIGIN_REGEX, origin))


async def handle(ws: WebSocket) -> None:
    from . import main as m  # lazy: avoids a circular import; reuses the existing rate limiters

    if not _origin_ok(ws):
        await ws.close(code=1008)
        return
    await ws.accept()

    async def tell(**kw):
        try:
            await ws.send_text(json.dumps(kw))
        except Exception:
            pass

    async def fail(msg: str):
        await tell(type="error", message=msg)
        try:
            await ws.close()
        except Exception:
            pass

    sid = ws.query_params.get("session_id", "")
    if not config.VOICE_AVAILABLE:
        return await fail("Live voice is not enabled: add OPENROUTER_API_KEY to backend/.env and restart the backend. You can keep typing.")
    ip = ws.client.host if ws.client else "x"
    try:
        m._check("voice:" + ip, config.VOICE_STARTS_PER_HOUR, 3600, "Voice session limit reached for this hour. You can keep going by typing.")
    except HTTPException as e:
        return await fail(e.detail)
    s, hist = await asyncio.to_thread(_load, sid)
    if not s:
        return await fail("Session not found.")
    if m._voice_starts[sid] >= config.VOICE_STARTS_PER_SESSION:
        return await fail("Voice reconnect limit reached for this session. You can keep going by typing.")
    m._voice_starts[sid] += 1

    try:
        up = await _connect()
    except Exception as e:
        return await fail(str(e))

    tag = sid[:6]
    st = {"ready": False, "seg": None, "coach": "", "coach_saved": False, "frames": 0, "bytes": 0, "peak": 0,
          "win_frames": 0, "audio_out": 0, "resp_audio": 0, "seen": {},
          "speaking": False, "closing": None, "close_sent": False, "complete_sent": False}
    log.info("%s relay: client connected, upstream open (model=%s, stt=%s)", tag, config.OPENROUTER_REALTIME_MODEL, config.OPENROUTER_STT_MODEL)
    prebuf: deque = deque(maxlen=750)  # last ~30 s of mic audio (40 ms chunks); the last 400 ms lead-in each turn
    transcribing: set = set()
    placeholders: set = set()

    async def up_send(o: dict):
        await up.send(json.dumps(o))

    instructions = ai.coach_instructions(s, hist)  # same coach rules + the stored typed/spoken history
    checks: set = set()
    guidance = ai.coach_instructions(s, hist, mid_call=True)  # baseline: update only when this changes
    seq = {"next": 0, "applied": 0}

    async def send_complete():
        if st["complete_sent"]:
            return
        st["complete_sent"] = True
        await tell(type="complete", reason=st["closing"])

    async def close_out(reason: str, said_by_model: bool):
        """End the interview: the live coach says a short goodbye (no new question), then the browser moves to analysis.
        said_by_model: the student asked to finish and the coach is already answering that, so it needs no second goodbye."""
        if st["closing"]:
            return
        st["closing"] = reason
        await asyncio.to_thread(m.mark_complete, sid, reason)
        if st["speaking"]:
            return  # response.done completes it (student request) or sends the goodbye first (app decision)
        if said_by_model:
            await send_complete()  # the coach already answered "let's finish"
        else:
            await send_goodbye()

    async def send_goodbye():
        if st["close_sent"]:
            return
        st["close_sent"] = True
        await up_send({"type": "response.create", "response": {"instructions": interview.closing_instructions(st["closing"])}})

    async def recheck(n: int):
        """After a student turn: run the backend readiness check and, if the guidance changed, tell the live coach.
        It runs beside the conversation, so Ivy acts on the result from the following turn."""
        nonlocal guidance
        try:
            status = await asyncio.to_thread(m.voice_status, sid, hist)
            fresh = status["instructions"]
            if n < seq["applied"]:
                return  # a later check already finished; never put older guidance back
            seq["applied"] = n
            if status["stop"]:
                await close_out(status["stop"], said_by_model=status["stop"] == "student_request")
            if fresh and fresh != guidance:
                guidance = fresh
                await up_send({"type": "session.update", "session": {"type": "realtime", "instructions": fresh}})
        except Exception as e:
            log.warning("%s readiness update failed: %s", tag, type(e).__name__)

    def schedule_recheck():
        seq["next"] += 1
        task = asyncio.create_task(recheck(seq["next"]))
        checks.add(task)
        task.add_done_callback(checks.discard)

    await up_send({
        "type": "session.update",
        "session": {
            "type": "realtime",
            "instructions": instructions,
            "output_modalities": ["audio"],
            "audio": {
                # eagerness "low": waits longer before deciding the student has finished, so thinking pauses mid-answer are tolerated.
                # No idle/silence timeout is set anywhere: a student may take as long as they need before speaking.
                "input": {"format": {"type": "audio/pcm", "rate": SR}, "turn_detection": {"type": "semantic_vad", "eagerness": config.VOICE_EAGERNESS}},
                "output": {"format": {"type": "audio/pcm", "rate": SR}, "voice": config.VOICE},
            },
        },
    })

    async def transcribe(mid: int, pcm: bytes):
        text = ""
        t0 = time.time()
        log.info("%s stt: request sent (%.1fs of audio, model=%s)", tag, len(pcm) / (2 * SR), config.OPENROUTER_STT_MODEL)
        try:
            text = await asyncio.to_thread(_stt, pcm)
            log.info("%s stt: ok in %.1fs, %d chars", tag, time.time() - t0, len(text))
        except Exception as e:
            log.warning("%s stt: FAILED after %.1fs: %s", tag, time.time() - t0, e)
        if text:
            await asyncio.to_thread(_update, mid, text)
            await tell(type="student_final", id=mid, text=text)
            if interview.wants_to_finish(text):
                await close_out("student_request", said_by_model=True)
            schedule_recheck()
        else:
            await asyncio.to_thread(_delete, mid)
            await tell(type="student_drop", id=mid)
        placeholders.discard(mid)

    async def save_coach(text: str):
        text = text.strip()
        if not text or st["coach_saved"]:
            return
        st["coach_saved"] = True
        mid = await asyncio.to_thread(_save, sid, "assistant", text)
        if mid:
            await tell(type="coach", id=mid, text=text)

    async def interrupt():
        """Stop a reply that is still being spoken before asking for another: the API allows one at a time."""
        if st["speaking"]:
            await up_send({"type": "response.cancel"})
            await tell(type="clear")

    async def client_to_up():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes") is not None:
                chunk = msg["bytes"]
                st["frames"] += 1
                st["win_frames"] += 1
                st["bytes"] += len(chunk)
                st["peak"] = max(st["peak"], _peak(chunk))
                if not st["ready"]:
                    continue
                await up_send({"type": "input_audio_buffer.append", "audio": base64.b64encode(chunk).decode()})
                if st["seg"] is not None:
                    st["seg"].extend(chunk)
                else:
                    prebuf.append(chunk)
            elif msg.get("text"):
                try:
                    j = json.loads(msg["text"])
                except Exception:
                    continue
                if j.get("type") == "end":
                    return
                if j.get("type") == "commit" and st["ready"]:
                    # "I'm done speaking": end the turn manually in case voice detection did not.
                    if st["seg"] is None:  # no turn was opened: rebuild it from recent audio so STT still gets the words
                        chunks = list(prebuf)
                        first = next((i for i, c in enumerate(chunks) if _peak(c) > 800), None)
                        if first is None:
                            log.warning("%s manual commit: no speech-level audio in the last 30s", tag)
                            await tell(type="notice", message="No speech was picked up from your microphone yet. Check the level meter, then try again.")
                            continue
                        st["seg"] = bytearray(b"".join(chunks[max(0, first - 10):]))
                        prebuf.clear()
                    log.info("%s manual commit requested (turn audio so far %.1fs)", tag, len(st["seg"]) / (2 * SR))
                    await up_send({"type": "input_audio_buffer.commit"})
                    await up_send({"type": "response.create"})
                if j.get("type") == "focus" and st["ready"] and not st["closing"]:
                    idea = str(j.get("text", "")).strip()[:200]
                    if idea:  # steers the next spoken question only; nothing is saved as the student's words
                        await interrupt()
                        await up_send({"type": "response.create",
                                       "response": {"instructions": guidance + interview.focus_instructions(idea)}})
                if j.get("type") == "text" and st["ready"]:
                    txt = str(j.get("text", "")).strip()[:4000]
                    if not txt:
                        continue
                    log.info("%s typed text received (%d chars) -> model", tag, len(txt))
                    mid = await asyncio.to_thread(_save, sid, "student", txt)
                    if not mid:
                        await tell(type="error", message="Conversation length limit reached. Press End interview to continue.")
                        continue
                    await tell(type="student_final", id=mid, text=txt)
                    await interrupt()
                    if interview.wants_to_finish(txt):
                        st["closing"] = "student_request"
                        await asyncio.to_thread(m.mark_complete, sid, "student_request")
                    await up_send({"type": "conversation.item.create",
                                   "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": txt}]}})
                    await up_send({"type": "response.create"})
                    schedule_recheck()

    async def up_to_client():
        async for raw in up:
            e = json.loads(raw)
            t = e.get("type")
            st["seen"][t] = st["seen"].get(t, 0) + 1
            if t not in ("response.output_audio.delta", "response.output_audio_transcript.delta", "openrouter.keepalive"):
                log.info("%s upstream: %s", tag, t)
            if t == "session.updated" and not st["ready"]:
                st["ready"] = True
                log.info("%s ready: browser told to start streaming mic; coach opening requested", tag)
                await tell(type="ready")
                # The coach speaks first, or answers what the student last typed. If her question is still waiting for an
                # answer she stays quiet and listens, rather than asking it (or a different one) on top.
                if not hist or hist[-1].role != "assistant":
                    await up_send({"type": "response.create"})
                schedule_recheck()  # catch up on anything said since the last check (no model call if nothing is new)
            elif t == "response.output_audio.delta":
                pcm_out = base64.b64decode(e.get("delta", ""))
                st["resp_audio"] += len(pcm_out)
                await ws.send_bytes(pcm_out)
            elif t == "input_audio_buffer.speech_started":
                log.info("%s vad: speech_started (mic frames received so far: %d)", tag, st["frames"])
                if st["seg"] is None:
                    st["seg"] = bytearray(b"".join(list(prebuf)[-10:]))
                    prebuf.clear()
                await tell(type="activity", value="listening")
                await tell(type="clear")  # barge-in: browser drops queued coach audio
            elif t == "input_audio_buffer.speech_stopped":
                await tell(type="activity", value="idle")
            elif t == "input_audio_buffer.committed":
                seg, st["seg"] = st["seg"], None
                if seg is None:
                    log.warning("%s vad: committed but no speech segment was captured", tag)
                else:
                    log.info("%s vad: committed turn: %.1fs audio, rms=%.0f, %s", tag, len(seg) / (2 * SR), _rms(bytes(seg)),
                             "sent to STT" if _loud(bytes(seg)) else "IGNORED (too short or too quiet)")
                if seg is not None and _loud(bytes(seg)):
                    mid = await asyncio.to_thread(_save, sid, "student", PLACEHOLDER)  # reserves the turn's place in order
                    if mid:
                        placeholders.add(mid)
                        await tell(type="student_pending", id=mid)
                        task = asyncio.create_task(transcribe(mid, bytes(seg)))
                        transcribing.add(task)
                        task.add_done_callback(transcribing.discard)
            elif t == "response.created":
                st["speaking"] = True
                st["coach"], st["coach_saved"], st["resp_audio"] = "", False, 0
                await tell(type="activity", value="speaking")
            elif t == "response.output_audio_transcript.delta":
                st["coach"] += e.get("delta", "")
            elif t == "response.output_audio_transcript.done":
                await save_coach(e.get("transcript") or st["coach"])
            elif t == "response.done":
                log.info("%s response.done: status=%s, audio sent to browser=%.1fs, transcript=%d chars", tag,
                         (e.get("response") or {}).get("status"), st["resp_audio"] / (2 * SR), len(st["coach"]))
                await save_coach(st["coach"])  # interrupted replies: keep the part that was spoken
                st["speaking"] = False
                await tell(type="response_done")
                if st["closing"]:
                    if st["close_sent"] or st["closing"] == "student_request":
                        await send_complete()  # the goodbye (or the coach's answer to "let's finish") has been spoken
                    else:
                        await send_goodbye()
            elif t == "error":
                err = e.get("error", {})
                if err.get("code") == "response_cancel_not_active":
                    continue  # the reply had already finished when we tried to interrupt it
                log.error("%s upstream ERROR: code=%s message=%s", tag, err.get("code"), str(err.get("message"))[:200])
                await tell(type="error", message=str(err.get("message", "Voice error"))[:300])

    async def stats():
        """Every 5 s: is the microphone actually reaching the server? Warns the student if it is not."""
        warned = False
        while True:
            await asyncio.sleep(5)
            n, st["win_frames"] = st["win_frames"], 0
            log.info("%s mic stats: %d frames in last 5s (expect ~125), total %d, peak level %d/32768, ready=%s",
                     tag, n, st["frames"], st["peak"], st["ready"])
            st["peak"] = 0
            if st["ready"] and n == 0 and not warned:
                warned = True
                log.warning("%s NO microphone audio reaching the server", tag)
                await tell(type="mic_silent")
            elif n > 0:
                warned = False

    async def cap():
        await asyncio.sleep(config.VOICE_MAX_SECONDS)
        await tell(type="limit")

    tasks = [asyncio.create_task(client_to_up()), asyncio.create_task(up_to_client()), asyncio.create_task(cap()), asyncio.create_task(stats())]
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for d in done:
            exc = d.exception()
            if isinstance(exc, websockets.ConnectionClosed):
                code = exc.rcvd.code if exc.rcvd else None
                reason = exc.rcvd.reason if exc.rcvd else ""
                log.warning("%s upstream closed: code=%s reason=%s", tag, code, reason)
                if code not in (1000, None) or reason:
                    await tell(type="error", message=f"Voice connection closed by the provider ({code} {reason})."[:200])
            elif exc and not isinstance(exc, asyncio.CancelledError):
                log.warning("voice relay error: %s", type(exc).__name__)
                await tell(type="error", message="The voice connection was interrupted. Press Reconnect, or keep typing.")
    finally:
        log.info("%s relay closing: frames_in=%d, upstream events seen=%s", tag, st["frames"], st["seen"])
        for t_ in [*tasks, *checks]:
            t_.cancel()
        try:
            await up.close()
        except Exception:
            pass
        if transcribing:  # let in-flight student transcripts land so extraction sees them
            await asyncio.wait(list(transcribing), timeout=12)
        for mid in list(placeholders):  # anything that never resolved must not pollute the transcript
            await asyncio.to_thread(_delete, mid)
        await tell(type="closed")
        try:
            await ws.close()
        except Exception:
            pass
