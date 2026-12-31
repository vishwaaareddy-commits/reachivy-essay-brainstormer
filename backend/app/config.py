import os
from dotenv import load_dotenv

load_dotenv()
load_dotenv("../.env")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
if OPENAI_API_KEY.startswith("your-"):
    OPENAI_API_KEY = ""
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
if OPENROUTER_API_KEY.startswith("your-") or OPENROUTER_API_KEY.startswith("sk-or-your"):
    OPENROUTER_API_KEY = ""
OPENROUTER_BASE = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
OPENROUTER_TEXT_MODEL = os.getenv("OPENROUTER_TEXT_MODEL", "openai/gpt-6-luna")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://reachivy:reachivy@localhost:5434/reachivy")
REALTIME_MODEL = os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime-2.1")
TRANSCRIBE_MODEL = os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-transcribe")
TEXT_MODEL = os.getenv("OPENAI_TEXT_MODEL", "gpt-6-luna")
VOICE = os.getenv("REALTIME_VOICE", "marin")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
# Allowed browser origins (CORS + the voice WebSocket). FRONTEND_ORIGIN may hold several, comma-separated.
# Trailing slashes are removed because browsers never send one. Local dev origins are always allowed.
ALLOWED_ORIGINS = list(dict.fromkeys(
    [o.strip().rstrip("/") for o in FRONTEND_ORIGIN.split(",") if o.strip()]
    + ["http://localhost:3000", "http://127.0.0.1:3000"]
))
# Optional regex for preview deployments, e.g. ^https://reachivy-essay-brainstormer-[a-z0-9-]+\.vercel\.app$
# Local development is always allowed on any port (Next.js moves to 3001+ when 3000 is busy), plus private network
# addresses when the backend is deliberately started for other devices (npm run dev:lan binds it to the network).
LOCAL_ORIGIN_REGEX = (r"^https?://(localhost|127\.0\.0\.1|\[::1\]|10(\.\d{1,3}){3}|192\.168(\.\d{1,3}){2}"
                      r"|172\.(1[6-9]|2\d|3[01])(\.\d{1,3}){2})(:\d+)?$")
FRONTEND_ORIGIN_REGEX = "|".join(f"(?:{r})" for r in (os.getenv("FRONTEND_ORIGIN_REGEX", "").strip(), LOCAL_ORIGIN_REGEX) if r)
MAX_MESSAGES = int(os.getenv("MAX_MESSAGES_PER_SESSION", "200"))
AI_RPM = int(os.getenv("AI_REQUESTS_PER_MINUTE", "20"))
VOICE_STARTS_PER_HOUR = int(os.getenv("VOICE_STARTS_PER_HOUR", "12"))
VOICE_STARTS_PER_SESSION = int(os.getenv("VOICE_STARTS_PER_SESSION", "6"))
# Text AI: OpenRouter first, OpenAI as optional fallback.
TEXT_PROVIDER = "openrouter" if OPENROUTER_API_KEY else ("openai" if OPENAI_API_KEY else "")
# Live voice runs through a backend relay to OpenRouter's Realtime (alpha) WebSocket API.
VOICE_AVAILABLE = bool(OPENROUTER_API_KEY)
OPENROUTER_REALTIME_URL = os.getenv("OPENROUTER_REALTIME_URL", "wss://openrouter.ai/api/alpha/realtime")
OPENROUTER_REALTIME_MODEL = os.getenv("OPENROUTER_REALTIME_MODEL", "openai/gpt-realtime-2.1")
# gpt-realtime-2.1 rejects input transcription, so student speech is transcribed separately with this STT model.
OPENROUTER_STT_MODEL = os.getenv("OPENROUTER_STT_MODEL", "mistralai/voxtral-mini-transcribe")
VOICE_EAGERNESS = os.getenv("VOICE_EAGERNESS", "low")  # semantic VAD: low = waits longest before deciding the student has finished
VOICE_TURN_GRACE_S = float(os.getenv("VOICE_TURN_GRACE_S", "0.9"))  # pause after a turn ends before Ivy replies; speech inside it continues the same answer
VOICE_MAX_SECONDS = int(os.getenv("VOICE_MAX_SECONDS", "1200"))
MOCK_MODE = not TEXT_PROVIDER

ANSWER_KEYS = [
    ("experience", "Important life experience"),
    ("challenge", "Challenge or turning point"),
    ("learned", "What they learned"),
    ("values", "Character and personal values"),
    ("skills", "Skills and strengths"),
    ("perspective", "How their perspective changed"),
    ("college", "Why this college"),
    ("future", "Future goals"),
]

# Default word allocation for 350 words; scaled for other limits.
SECTIONS = [
    ("Opening", 45),
    ("Life experience", 90),
    ("Character and values", 75),
    ("College connection", 90),
    ("Closing reflection", 50),
]
