# ReachIvy Essay Brainstormer

Ivy, an AI brainstorming coach for high-school students. She interviews the student by voice or text, shows what she understood, and turns it into an editable essay strategy report (default 350 words) with a designed PDF. It produces a plan, never a finished essay.

**Flow:** 1. Student details -> 2. Interview with Ivy -> 3. Analysis -> 4. Strategy report

**Stack:** Next.js (App Router, TS, Tailwind, Lucide) · FastAPI · SQLAlchemy · PostgreSQL (Docker) · OpenAI.

## Run it (Windows)

```
copy .env.example backend\.env      # then put your OPENROUTER_API_KEY in backend\.env
npm run setup                       # starts Postgres, creates venv, installs deps (once)
npm run dev                         # backend :8000 + frontend :3000
```
Open http://localhost:3000. Or run separately: `npm run db`, `npm run backend`, `npm run frontend`.

- `npm run backend` runs without auto-reload (uvicorn's `--reload` can hang on Windows and leave the API offline).
  Use `npm run backend:watch` for auto-reload while editing backend code.
- The app calls the API on port 8000 of the same host it was opened from (localhost, 127.0.0.1, ...), unless
  `NEXT_PUBLIC_API_URL` is set. To open it from another device on your network, run `npm run dev:lan` (the backend
  then listens on all network interfaces) and browse to `http://<this-computer's-IP>:3000`.
- If the page says it cannot reach the server, it names both addresses and retries by itself every few seconds.
Postgres is exposed on host port **5434** (to avoid clashing with a local Postgres on 5432). Tables are created automatically on backend start.

## Environment (backend/.env)
| Variable | Purpose |
|---|---|
| `OPENROUTER_API_KEY` | Text AI, voice and speech-to-text. Server-side only. |
| `OPENROUTER_TEXT_MODEL`, `OPENROUTER_REALTIME_MODEL`, `OPENROUTER_STT_MODEL` | Model choices (defaults in `.env.example`). |
| `DATABASE_URL` | Default matches docker-compose. |
| `OPENAI_API_KEY` | Optional text fallback only. |
| `MAX_MESSAGES_PER_SESSION`, `AI_REQUESTS_PER_MINUTE` | Cost limits. |

Frontend: `frontend/.env.local` -> `NEXT_PUBLIC_API_URL` (defaults to `http://localhost:8000`).

## How the interview works
- Chat and voice share one stored history. Switching between them keeps everything said.
- Ivy asks one question at a time. The server ends the interview when there is enough (after 4+ answers), at 9 answers, at about 9 minutes, or when the student asks ("let's finish" as its own sentence; the same words inside a story do not count).
- Idea chips steer Ivy's next question. They are never stored as something the student said.

## How voice works
1. The browser opens `ws://localhost:8000/api/voice/ws?session_id=...` (our backend; origin-checked and rate-limited).
2. The backend opens the OpenRouter Realtime (alpha) WebSocket with the key (server-side only), primes Ivy with the stored history, and relays audio both ways (PCM16, 24 kHz).
3. `gpt-realtime-2.1` rejects input transcription, so each student turn is transcribed with OpenRouter speech-to-text (`OPENROUTER_STT_MODEL`). Lines are saved server-side in order and echoed to the browser.

Limits: `VOICE_MAX_SECONDS` hard cap (default 20 min), 12 voice starts/hour/IP, 6 per session. The alpha API can change without notice.

## API
`POST /api/sessions` · `GET|DELETE /api/sessions/{id}` · `POST .../messages` · `POST .../chat` (body `{"focus": ...}` for an idea chip) · `POST .../suggest` · `POST .../interview/finish` · `POST .../analysis` · `PATCH .../answers` · `POST|GET|PUT .../report` · `GET .../report.pdf` · `WS /api/voice/ws`

Word budgets follow the student's story, are forced server-side to total exactly the word limit (each section 10-35%), and edits that do not total it are rejected.

## Tests
```
cd backend && .venv\Scripts\python -m unittest discover tests      # fake model, throwaway SQLite, no network
cd backend && .venv\Scripts\python tests/live_eval.py              # real text model, costs a few API calls
cd frontend && npx tsc --noEmit && npm run build                    # stop `npm run dev` before building
```

## Mock mode
Without an API key the backend runs in clearly bannered **MOCK MODE**: scripted questions, no voice, placeholder analysis and report text.

## Limitations
- No auth: sessions are identified by an unguessable ID only. Rate limiting is in-memory per IP.
- The PDF uses built-in fonts, so non-Latin characters (for example Devanagari) print as "?".
- Browser needs microphone permission for voice; use Chrome or Edge.

## Languages, voices and career discovery

Students choose a conversation language and Ivy's voice on the details screen, and can change both during the interview
(stored with the session as `_lang` / `_voice`; no schema change). Support levels were measured live with the existing
OpenRouter models (realtime voice `openai/gpt-realtime-2.1`, speech recognition `mistralai/voxtral-mini-transcribe`):

| Language | Text chat, analysis, report, PDF | Ivy speaks | Student's speech understood |
|---|---|---|---|
| English, Hindi | yes | yes | yes (verified) |
| Hinglish | yes (Roman script) | yes | yes, but transcribed in Devanagari |
| Marathi, Telugu | yes | yes | approximate (beta) |
| Tamil, Gujarati, Bengali | yes | yes | not reliable: voice input is not offered |

Voices: marin (default), cedar, coral, sage, shimmer, alloy, ash, ballad, echo, verse. All were verified to produce audio;
previews are real clips generated once per voice and language and cached in `backend/.cache/voice-previews/`. Changing
the language mid-call updates Ivy live; changing the voice reconnects the call (the provider fixes the voice per session).

When a student names a field (e.g. Data Science), Ivy explains it simply, names related paths and how they differ, and
asks what they enjoy. The report adds **F. Career Interest & Suitability Analysis**: alignment percentages estimated from
the student's own words (not an aptitude test), evidence marked "You said" or "Ivy's reading", and a preliminary status
when evidence is thin.
