# ReachIvy Essay Brainstormer

Voice-based AI brainstorming for college essays. A student talks with an AI coach (OpenAI Realtime over WebRTC), reviews what was learned, then gets an essay strategy and a word-allocated outline (default 350 words). It produces a plan, not a finished essay.

**Stack:** Next.js (App Router, TS, Tailwind, Lucide) · FastAPI · SQLAlchemy · PostgreSQL (Docker) · OpenAI.

## Run it (Windows)

```
copy .env.example backend\.env      # then put your OPENAI_API_KEY in backend\.env
npm run setup                       # starts Postgres, creates venv, installs deps (once)
npm run dev                         # backend :8000 + frontend :3000
```
Open http://localhost:3000. Or run separately: `npm run db`, `npm run backend`, `npm run frontend`.
Postgres is exposed on host port **5433** (to avoid clashing with a local Postgres on 5432). Tables are created automatically on backend start.

## Environment (backend/.env)
| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Required for voice, AI follow-ups, extraction, strategy, outline. Server-side only. |
| `DATABASE_URL` | Default matches docker-compose. |
| `OPENAI_REALTIME_MODEL` | Voice model (default `gpt-realtime-2.1`). |
| `OPENAI_TRANSCRIBE_MODEL` | Input transcription (default `gpt-transcribe`). |
| `OPENAI_TEXT_MODEL` | Text model for strategy/outline/extraction/typed chat (default `gpt-6-luna`; called via the Responses API). |
| `MAX_MESSAGES_PER_SESSION`, `AI_REQUESTS_PER_MINUTE` | Cost limits. |

Model IDs `gpt-realtime-2.1`, `gpt-transcribe` and `gpt-6-luna` were checked against the OpenAI models catalog. **They have not been exercised with a live key.** Original note: model IDs were taken from OpenAI's models page at build time and not exercised with a live key.** If a call fails with "model not found", change the ID in `.env` — nothing is hardcoded.
Frontend: `frontend/.env.local` → `NEXT_PUBLIC_API_URL=http://localhost:8000`.

## How voice works
1. The browser opens `ws://localhost:8000/api/voice/ws?session_id=...` (our backend; origin-checked and rate-limited).
2. The backend opens `wss://openrouter.ai/api/alpha/realtime?model=openai/gpt-realtime-2.1` with the key (server-side only), primes the coach with the stored typed and spoken history, and relays audio both ways (PCM16, 24 kHz).
3. The coach's transcript comes from the model's own events. `gpt-realtime-2.1` rejects input transcription, so the relay captures each student turn's audio and transcribes it with OpenRouter speech-to-text (`OPENROUTER_STT_MODEL`). Lines are saved server-side in order and echoed to the browser.
4. Typed text during a call goes through the same socket. Typed-only mode never opens it.

Limits: 10 min UI timer, `VOICE_MAX_SECONDS` hard cap (default 20 min), 12 voice starts/hour/IP, 6 per session. OpenRouter alpha: 30 min sessions, 5 concurrent, ~$0.50 balance hold per session. The alpha API can change without notice.

## API
`POST /api/sessions` · `GET|DELETE /api/sessions/{id}` · `POST /api/sessions/{id}/messages` · `POST /api/sessions/{id}/chat` (typed-fallback coach turn) · `POST /api/voice/session` · `PATCH /api/sessions/{id}/answers` · `POST /api/sessions/{id}/extract` · `POST /api/sessions/{id}/strategy` · `POST|PUT /api/sessions/{id}/outline`

Outline word allocations are computed server-side (45/90/75/90/50 for 350, scaled otherwise) and always sum to the word limit; edits that don't sum are rejected.

## Typed mode
"Type instead of speaking" runs the same conversation as text. Typed and spoken turns share one stored history; a new voice call is primed with it, and typed text sent during a live call goes into the voice session.

## Mock mode
Without an API key the backend runs in clearly bannered **MOCK MODE**: scripted questions, no voice, placeholder strategy/outline text. It exists only so the flow can be clicked through.

## Limitations
- Voice, AI follow-ups and generated content need a real API key and have not been tested with live credentials in this build.
- No auth: sessions are identified by an unguessable ID only. Rate limiting is in-memory per IP.
- Browser needs microphone permission; use Chrome/Edge/Safari.
