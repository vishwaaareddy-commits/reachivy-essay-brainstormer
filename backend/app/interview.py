"""Interview control: when to stop, phases, and contextual suggestions. Pure logic plus one grounded model call.

Phases are stored in the existing answers JSON (key "_phase"), so no database change is needed:
  interview -> analysis (personal story analysed, university and goals collected) -> report
"""
import re
from datetime import datetime
from typing import Dict, List, Optional

from . import ai

MIN_TURNS = 4           # never stop earlier than this unless the student asks
MAX_TURNS = 12          # hard cap on student answers
TIME_LIMIT_S = 14 * 60  # soft cap (the target is 8-10 minutes; slower typists still get the career half). Below BREAK_S.
TARGET_TURNS = 10       # what the progress bar is measured against
DISCOVERY_TURNS = 5     # stage 1 (getting to know the student) is about the first half; then stage 2 (career and future)
READY_MIN_TURNS = 2 * DISCOVERY_TURNS  # "enough information" never ends it before the career half has had as many answers
PLACEHOLDER = "\u2026"

PHASES = ("interview", "analysis", "report")

# A wish to finish is only honoured when it is what the message is *about*: the closing sentence, said on its own.
# The same words inside a story ("when I'm done with school...", "my coach said that's enough") never end the interview.
_LEAD = r"(?:(?:ok(?:ay)?|yes|yeah|no|um+|uh+|so|well|and|alright|right|thanks|thank you|ivy|i think|i guess|honestly|actually|please)[ ,]+)*"
_CORE = (
    r"(?:that(?:'s| is) (?:enough|all|everything|it)(?: from me| i (?:have|wanted to (?:say|share))(?: to (?:say|share|add))?)?"
    r"|(?:that|this) should be enough"
    r"|i think (?:that(?:'s| is)|we(?:'re| are)) (?:enough|done|good)"
    r"|let(?:'s| us) (?:finish|wrap (?:it |this )?up|stop|end)(?: (?:it|this|here|there|the interview))?"
    r"|i(?:'m| am) (?:done|finished)(?: (?:sharing|answering|talking))?"
    r"|(?:can|could|may|shall) we (?:please )?(?:stop|finish|end|wrap up)(?: (?:it|this|the interview))?"
    r"|we can (?:stop|finish|end|wrap up)"
    r"|i(?: want|'d like| would like| wanna) (?:to )?(?:stop|finish|end)(?: (?:it|this|the interview))?"
    r"|(?:i have )?nothing (?:more|else) to (?:add|say|share)"
    r"|i (?:don't|do not) have anything (?:more|else) to (?:add|say|share)"
    r"|(?:end|finish|stop) (?:the )?interview)"
)
_TAIL = r"(?:[ ,]+(?:now|here|there|please|thanks|thank you|for now|for today|ivy|i think))*"
_FINISH = re.compile(rf"{_LEAD}{_CORE}{_TAIL}", re.I)
_THANKS = re.compile(r"(?:ok(?:ay)?[ ,]*)?(?:thanks|thank you)(?: so much| ivy| very much)*", re.I)
# Hindi / Hinglish closers (Latin or Devanagari). Like the English ones, only a whole final sentence counts, so
# "phir sab theek ho gaya" inside a story does not end the interview.
_FINISH_IN = re.compile(
    r"(?:(?:ok(?:ay)?|achha|accha|theek hai|thik hai|chalo|bas|ji|ivy|thank you|thanks|dhanyavaad)[ ,]+)*"
    r"(?:bas itna(?: hi)?|itna hi|ho gaya|ho gya|khatam karte hain|khatam karo|khatam kar(?:te|o)? (?:hain|do)?|finish karte hain|"
    r"finish karo|end karte hain|bas karo|ab bas|bas)"
    r"(?:[ ,]+(?:hai|hain|hi|ji|ivy|ab|abhi|yahin|yahi|thank you|thanks))*"
    r"|(?:(?:ठीक है|अच्छा|चलो|बस|जी)[ ,]+)*(?:बस इतना(?: ही)?|इतना ही|हो गया|खत्म करते हैं|ख़त्म करते हैं|खत्म करो|बस करो|अब बस|बस)"
    r"(?:[ ,]+(?:है|हैं|ही|जी|अब|यहीं))*", re.I)
_IDK = re.compile(
    r"\b(i (really )?(don'?t|do not) know|not sure|no idea|i can'?t (think|say|explain)|hard to say|i'?m (stuck|blank)|"
    r"nothing comes to mind|don'?t remember)\b",
    re.I,
)


def wants_to_finish(text: str) -> bool:
    t = (text or "").replace("\u2019", "'").strip()
    sentences = [x.strip(" \t\n,;:-") for x in re.split(r"[.!?\n\u2026\u0964]+", t)]  # \u0964: Devanagari full stop
    sentences = [x for x in sentences if x and not _THANKS.fullmatch(x)]
    if not sentences:
        return False
    last = sentences[-1].rstrip("।")
    if _FINISH.fullmatch(last) or _FINISH_IN.fullmatch(last):
        return True
    # "I've told you the main story, let's finish": a comma clause only counts in a short message.
    clauses = [c.strip() for c in re.split(r"[,;]", last) if c.strip() and not _THANKS.fullmatch(c.strip())]
    return len(t.split()) <= 12 and len(clauses) > 1 and bool(_FINISH.fullmatch(clauses[-1]) or _FINISH_IN.fullmatch(clauses[-1]))


def is_unsure(text: str) -> bool:
    t = (text or "").strip()
    return bool(_IDK.search(t)) or len(t.split()) <= 3


def student_msgs(s) -> List:
    return [m for m in s.messages if m.role == "student" and m.content.strip() and m.content != PLACEHOLDER]


def turns(s) -> int:
    return len(student_msgs(s))


def phase(s) -> str:
    p = (getattr(s, "answers", None) or {}).get("_phase")
    return p if p in PHASES else "interview"


BREAK_S = 15 * 60  # a silence this long means the student stepped away and came back later


def elapsed_seconds(s, now: Optional[datetime] = None) -> float:
    """Time spent in the interview. Long breaks (a session resumed the next day) are not counted."""
    stamps = [m.created_at for m in s.messages if m.created_at]
    if not stamps:
        return 0.0
    stamps.append(now or datetime.utcnow())
    gaps = ((b - a).total_seconds() for a, b in zip(stamps, stamps[1:]))
    return sum(g for g in gaps if 0 < g <= BREAK_S)


def stop_reason(s, ready: bool = False, now: Optional[datetime] = None) -> Optional[str]:
    """Why the interview should end now, or None to continue. Order matters: the student's wish always wins."""
    ms = student_msgs(s)
    if not ms:
        return None
    if wants_to_finish(ms[-1].content):
        return "student_request"
    n = len(ms)
    if n >= MAX_TURNS:
        return "turn_limit"
    if n >= MIN_TURNS and elapsed_seconds(s, now) >= TIME_LIMIT_S:
        return "time_limit"
    if n >= READY_MIN_TURNS and ready:
        return "enough_information"
    return None


CLOSING = {
    "student_request": "Of course. Thank you for sharing all of that. I have enough information to work with now.",
    "enough_information": "Thank you. I have enough information about your story now.",
    "turn_limit": "Thank you. We have covered plenty, and I have enough information to work with now.",
    "time_limit": "Thank you. We have reached a good length, and I have enough information to work with now.",
}


# The typed closing line in the student's chosen language (English keeps the reason-specific wording above).
CLOSING_LANG = {
    "hi": "धन्यवाद! आपने बहुत अच्छी बातें बताईं, अब मेरे पास काफ़ी जानकारी है। अब मैं इसका analysis करूँगी, और essay strategy report से पहले आप सब कुछ देखकर ठीक कर सकेंगे।",
    "hinglish": "Thank you! Aapne bahut achhi baatein share ki, ab mere paas kaafi information hai. Ab main iska analysis karungi, aur essay strategy report se pehle aap sab review karke correct kar sakte hain.",
    "mr": "धन्यवाद! तुम्ही खूप छान गोष्टी सांगितल्या, आता माझ्याकडे पुरेशी माहिती आहे. आता मी त्याचे analysis करेन, आणि essay strategy report आधी तुम्ही सगळं पाहून दुरुस्त करू शकाल.",
    "te": "ధన్యవాదాలు! మీరు చాలా మంచి విషయాలు చెప్పారు, ఇప్పుడు నా దగ్గర సరిపడా సమాచారం ఉంది. ఇప్పుడు నేను దీన్ని analysis చేస్తాను, essay strategy report ముందు మీరు అన్నీ చూసి సరిచేయవచ్చు.",
    "ta": "நன்றி! நீங்கள் நிறைய நல்ல விஷயங்களைப் பகிர்ந்தீர்கள், இப்போது என்னிடம் போதுமான தகவல் உள்ளது. இப்போது நான் இதை analysis செய்கிறேன்; essay strategy report-க்கு முன் நீங்கள் எல்லாவற்றையும் பார்த்துத் திருத்தலாம்.",
    "gu": "આભાર! તમે ઘણી સરસ વાતો કહી, હવે મારી પાસે પૂરતી માહિતી છે. હવે હું તેનું analysis કરીશ, અને essay strategy report પહેલાં તમે બધું જોઈને સુધારી શકશો.",
    "bn": "ধন্যবাদ! আপনি অনেক সুন্দর কথা বললেন, এখন আমার কাছে যথেষ্ট তথ্য আছে। এবার আমি এর analysis করব, আর essay strategy report-এর আগে আপনি সবকিছু দেখে ঠিক করে নিতে পারবেন।",
}


def closing_message(reason: str, lang: str = "en") -> str:
    if lang in CLOSING_LANG:
        return CLOSING_LANG[lang]
    return (CLOSING.get(reason, CLOSING["enough_information"])
            + " I'll now analyse what you told me. You'll be able to review it and correct anything before your essay strategy report.")


def closing_instructions(reason: str, lang: str = "en") -> str:
    """For a live voice call: a one-off instruction for the final spoken turn. It replaces the session instructions for that
    turn, so it carries the student's language itself."""
    from . import prefs  # lazy: prefs is independent of this module
    lead = "The student asked to finish. " if reason == "student_request" else "The app has decided the interview is complete. "
    return (lead + "Say a warm closing in at most two short sentences: thank them, say you now have enough information, and that you "
            "will analyse it so they can review it next. Do NOT ask any question and do not invite more answers."
            + prefs.coach_language(lang))


def state(s) -> Dict:
    ans = s.answers or {}
    return {"phase": phase(s), "turns": turns(s), "target_turns": TARGET_TURNS, "max_turns": MAX_TURNS, "stage": stage(s),
            "complete": phase(s) != "interview", "reason": ans.get("_stop_reason")}


# ---------------- coach guidance appended to the instructions for the current turn ----------------
def stage(s) -> str:
    """'discovery' (getting to know the student) for about the first half, then 'career' (career and future)."""
    return "discovery" if turns(s) < DISCOVERY_TURNS else "career"


STAGE_GUIDE = {
    "discovery": ("CONVERSATION STAGE 1 of 2: GETTING TO KNOW THE STUDENT. Keep it friendly and light at first; go deeper only as they "
                  "open up. Choose the next topic from what they just said: who they are, what they study, what they enjoy, how others "
                  "see them, experiences that shaped their thinking, something they are proud of, a challenge that taught them something. "
                  "If one experience looks promising for the essay, follow it for a question or two. Do NOT offer lists of careers yet: if they "
                  "mention a subject or activity they like, show interest and keep getting to know them (you will explore careers in "
                  "stage 2). Only if they say they want a particular course or career, give one CAREER GUIDANCE turn, then carry on."),
    "bridge": ("CONVERSATION STAGE 2 of 2 STARTS NOW: CAREER AND FUTURE. Make a natural bridge from what they have shared (for example "
               "linking something they enjoy or did to what they might like to do next), then ask an open question about the work, "
               "subjects or future they are drawn to."),
    "career": ("CONVERSATION STAGE 2 of 2: CAREER AND FUTURE. Cover, as it fits, what kind of work they enjoy, preferred subjects and "
               "activities, skills and strengths, industries and careers, courses and pathways, and long-term ambitions; skip what they "
               "have already told you. Give CAREER GUIDANCE: suggest possibilities and ask which genuinely interest them. If they are "
               "unsure, help them explore with a few options. Where it fits, link an interest to the experience that sparked it."),
}


def progress_guidance(s) -> str:
    n = turns(s)
    left = max(0, MAX_TURNS - n)
    st = stage(s)
    lines = [f"\n\nINTERVIEW PROGRESS (from the app): the student has given {n} answer(s); the conversation aims for about "
             f"{TARGET_TURNS} and allows at most {left} more questions."]
    if n == 0:
        lines.append("Ask the opening question only.")
    else:
        lines.append(STAGE_GUIDE["bridge" if n == DISCOVERY_TURNS else st])
    ms = student_msgs(s)
    if ms and is_unsure(ms[-1].content):
        lines.append("The student's last answer was short or unsure. Do not repeat the question. Say it is fine, and make it easier: "
                     "ask about one concrete moment or detail, and tell them options are shown on their screen to help them think.")
    lines.append(asked_guidance(s))
    return "\n".join(x for x in lines if x)


def asked_guidance(s) -> str:
    """The questions Ivy has already asked, so she builds on answers instead of asking the same thing twice."""
    asked = [q for q in (ai.last_question(m.content) for m in s.messages if m.role == "assistant") if q][-10:]
    if not asked:
        return ""
    return ("QUESTIONS YOU HAVE ALREADY ASKED (oldest first):\n" + "\n".join(f"- {q[:180]}" for q in asked) +
            "\nDo not ask any of these again, in the same or different words. If the student answered one, use that answer and go "
            "deeper or move on. If they did not answer one, do not ask it again straight away: follow what they did say. You may "
            "come back to it once, later, from a new angle that connects to something specific they have told you since. Re-ask "
            "only when an answer was genuinely unclear, and then say exactly what you need clarified.")


def focus_instructions(focus: str) -> str:
    """The student tapped a suggestion chip. It steers the next question; it is never a statement about the student."""
    idea = " ".join(str(focus or "").replace('"', "'").split())[:160]
    return (f'\n\nTHE STUDENT TAPPED AN IDEA CARD TO EXPLORE: "{idea}". This is only a direction they are curious about, NOT a fact '
            "about them and not something they said. Your next question MUST be clearly about THIS idea, using its own words or meaning, "
            "not just the previous thread. Ask ONE open question that lets them say whether it applies and tell you about it in their own "
            "words. Connect it to what they have already told you. Do not assume it happened.")


# ---------------- suggestions ----------------
SUGGEST_PROMPT = (
    "You help a high-school student who is brainstorming a college essay with an interviewer called Ivy. You are shown the "
    "interview so far. Offer directions the student could explore NEXT, to help if they feel stuck. "
    "Return JSON {\"lead\": string, \"options\": [string], \"detail_tip\": string}. "
    "'options': 3 or 4 short idea labels (3 to 9 words each) that the student can tap, each grounded in something the student "
    "actually said, naming their own people, places or activities, and each opening a DIFFERENT direction, for example a "
    "particular moment, a difficulty, a choice they made, or a change in how they think. Write them as topics to explore "
    "('The first conversation with a stranger'), never as claims about the student. You must never add events, feelings or "
    "achievements they did not mention, and never offer something they have already explained fully. "
    "'lead': one friendly sentence under 20 words inviting them to pick one or answer in their own way. "
    "'detail_tip': one short sentence naming the kind of detail that would strengthen their last answer, or an empty string."
)


def clean_suggestions(raw: dict, limit: int = 4) -> Dict:
    opts = raw.get("options") if isinstance(raw, dict) else None
    out: List[str] = []
    for o in opts if isinstance(opts, list) else []:
        if isinstance(o, dict):
            o = o.get("text") or o.get("option") or ""
        o = str(o or "").strip().rstrip()
        if 3 <= len(o) <= 160 and o.lower() not in {x.lower() for x in out}:
            out.append(o)
    lead = str((raw or {}).get("lead") or "").strip()[:200]
    tip = str((raw or {}).get("detail_tip") or "").strip()[:200]
    out = out[:limit]
    if out and not lead:
        lead = "Want to explore one of these? It's fine if none fit."
    return {"lead": lead if out else "", "options": out, "detail_tip": tip}


def mock_suggestions(last: str) -> Dict:
    """Mock mode: generic, clearly not model-written angles that do not claim anything about the student."""
    if not (last or "").strip():
        return {"lead": "", "options": [], "detail_tip": ""}
    return {
        "lead": "[MOCK] Which of these angles feels closest to your real experience? It's fine if none fit.",
        "options": ["What you learned about yourself", "How it changed the way you see other people", "A decision you made on your own"],
        "detail_tip": "A specific moment, what you did, and what happened next.",
    }


def suggest_context(s) -> str:
    turns_ = [m for m in s.messages if m.content.strip() and m.content != PLACEHOLDER][-14:]
    return (f"Essay prompt: {s.prompt}\n\nInterview so far:\n"
            + "\n".join(("STUDENT: " if m.role == "student" else "IVY: ") + m.content[:1200] for m in turns_))


def make_suggestions(s, mock: bool) -> Dict:
    ms = student_msgs(s)
    if not ms:
        return {"lead": "", "options": [], "detail_tip": "", "unsure": False}
    last = ms[-1].content
    from . import prefs
    res = mock_suggestions(last) if mock else clean_suggestions(ai.chat_json(SUGGEST_PROMPT + prefs.output_language(prefs.lang_of(s)), suggest_context(s)))
    res["unsure"] = is_unsure(last)
    return res
