"""Conversation language, Ivy's voice and career discovery.

Support levels come from live tests of the providers this app already uses (OpenRouter):
* Ivy's speech (openai/gpt-realtime-2.1) produced audio in every language below.
* Recognition of the student's speech (mistralai/voxtral-mini-transcribe) was checked by transcribing that speech:
  English and Hindi were exact; Hinglish was understood but is written in Devanagari; Marathi was approximate and Telugu
  came back in Latin letters (both "beta"); Tamil, Gujarati and Bengali were not recognised reliably, so voice input is
  not offered for them (typed conversation, analysis and report work in all of them).
* Voices: all ten ids below were accepted by the realtime endpoint and produced audio. No other voice ids are offered.

Preferences are stored in the session's existing answers JSON (keys "_lang", "_voice"), so no schema change is needed.
"""
import re
from typing import Dict, List, Optional

DEFAULT_LANG = "en"
DEFAULT_VOICE = "marin"

# voice: "full" = speak + understand reliably; "beta" = Ivy speaks it, recognition is approximate; "text" = typing only.
# stt: language hint the speech-recognition model accepts (others are rejected by the model, so none is sent).
LANGUAGES: Dict[str, dict] = {
    "en": {"name": "English", "native": "English", "voice": "full", "stt": "en", "note": "",
           "style": ""},
    "hi": {"name": "Hindi", "native": "हिन्दी", "voice": "full", "stt": "hi", "note": "",
           "style": ("everyday conversational Hindi written in Devanagari, the way a friendly counsellor talks to a student, not formal "
                     "textbook Hindi. Keep technical, career and subject names in English (Latin letters): Data Science, Machine "
                     "Learning, AI, Python, Analytics, college, essay. Example tone: 'Achha, aapko Data Science mein interest hai. Is "
                     "field mein data ko samajhna, patterns identify karna aur problems solve karna important hota hai.' (written in "
                     "Devanagari, with the English terms kept in English).")},
    "hinglish": {"name": "Hinglish", "native": "Hinglish", "voice": "full", "stt": "hi",
                 "note": "Your spoken words will appear in Hindi script; Ivy still replies in Hinglish.",
                 "style": ("natural Hinglish written in Latin (Roman) letters, mixing Hindi and English the way urban Indian students "
                           "talk. Keep technical and career terms in English (Data Science, Machine Learning, Python, AI, Analytics). "
                           "Example: 'Achha, aapko Data Science mein interest hai. Is field mein hum data ko analyse karke patterns "
                           "find karte hain aur real-world problems solve karte hain.' Never translate technical terms into awkward Hindi.")},
    "mr": {"name": "Marathi", "native": "मराठी", "voice": "beta", "stt": None,
           "note": "Ivy speaks Marathi. Recognition of spoken Marathi is approximate, so typing is more reliable.",
           "style": "natural, conversational Marathi in Devanagari (not formal or literary). Keep technical and career terms in English."},
    "te": {"name": "Telugu", "native": "తెలుగు", "voice": "beta", "stt": None,
           "note": "Ivy speaks Telugu. Spoken Telugu is transcribed in Latin letters, so typing is more reliable.",
           "style": "natural, conversational Telugu in Telugu script (not formal). Keep technical and career terms in English."},
    "ta": {"name": "Tamil", "native": "தமிழ்", "voice": "text", "stt": None,
           "note": "Voice conversation is not available in Tamil yet: speech recognition cannot reliably understand it. Type in Tamil and Ivy replies in Tamil.",
           "style": "natural, conversational Tamil in Tamil script (not formal). Keep technical and career terms in English."},
    "gu": {"name": "Gujarati", "native": "ગુજરાતી", "voice": "text", "stt": None,
           "note": "Voice conversation is not available in Gujarati yet: speech recognition cannot reliably understand it. Type in Gujarati and Ivy replies in Gujarati.",
           "style": "natural, conversational Gujarati in Gujarati script (not formal). Keep technical and career terms in English."},
    "bn": {"name": "Bengali", "native": "বাংলা", "voice": "text", "stt": None,
           "note": "Voice conversation is not available in Bengali yet: speech recognition cannot reliably understand it. Type in Bengali and Ivy replies in Bengali.",
           "style": "natural, conversational Bengali in Bengali script (not formal). Keep technical and career terms in English."},
}

# Realtime voice ids verified live. Descriptions are deliberately neutral: students judge each voice by its preview.
VOICES: List[dict] = [
    {"id": "marin", "label": "Marin", "note": "Ivy's default voice"},
    {"id": "cedar", "label": "Cedar", "note": ""},
    {"id": "coral", "label": "Coral", "note": ""},
    {"id": "sage", "label": "Sage", "note": ""},
    {"id": "shimmer", "label": "Shimmer", "note": ""},
    {"id": "alloy", "label": "Alloy", "note": ""},
    {"id": "ash", "label": "Ash", "note": ""},
    {"id": "ballad", "label": "Ballad", "note": ""},
    {"id": "echo", "label": "Echo", "note": ""},
    {"id": "verse", "label": "Verse", "note": ""},
]
VOICE_IDS = {v["id"] for v in VOICES}

# Short preview lines (spoken by the chosen voice in the chosen language).
PREVIEW = {
    "en": "Hi, I'm Ivy. Let's discover your story together.",
    "hi": "नमस्ते, मैं Ivy हूँ। चलिए, साथ मिलकर आपकी कहानी ढूँढते हैं।",
    "hinglish": "Hi, main Ivy hoon. Chaliye, saath milkar aapki story discover karte hain.",
    "mr": "नमस्कार, मी Ivy आहे. चला, आपण मिळून तुमची गोष्ट शोधूया.",
    "te": "నమస్తే, నేను Ivy. మనం కలిసి మీ కథను కనుగొందాం.",
    "ta": "வணக்கம், நான் Ivy. நாம் சேர்ந்து உங்கள் கதையைக் கண்டுபிடிப்போம்.",
    "gu": "નમસ્તે, હું Ivy છું. ચાલો, સાથે મળીને તમારી વાર્તા શોધીએ.",
    "bn": "নমস্কার, আমি Ivy। চলুন, একসঙ্গে আপনার গল্পটা খুঁজে বের করি।",
}


def lang_of(s) -> str:
    code = (getattr(s, "answers", None) or {}).get("_lang") or DEFAULT_LANG
    return code if code in LANGUAGES else DEFAULT_LANG


def voice_of(s) -> str:
    v = (getattr(s, "answers", None) or {}).get("_voice") or DEFAULT_VOICE
    return v if v in VOICE_IDS else DEFAULT_VOICE


def stt_hint(s) -> Optional[str]:
    return LANGUAGES[lang_of(s)]["stt"]


def options() -> dict:
    return {"languages": [{"code": k, **{f: v[f] for f in ("name", "native", "voice", "note")}} for k, v in LANGUAGES.items()],
            "voices": VOICES, "default_language": DEFAULT_LANG, "default_voice": DEFAULT_VOICE}


def coach_language(code: str) -> str:
    """Appended to Ivy's interview instructions. English adds nothing (the original behaviour)."""
    if code == DEFAULT_LANG or code not in LANGUAGES:
        return ""
    L = LANGUAGES[code]
    return (f"\n\nLANGUAGE: The student chose {L['name']}. Speak and write ONLY in {L['name']}: {L['style']} Use simple words a "
            f"high-school student understands. If the student mixes in another language, understand it and still reply in "
            f"{L['name']}. Keep the same rules, tone and question style as above. Saying 'let's finish' in any language (for example "
            f"'bas', 'ho gaya', 'khatam karte hain') means they want to finish.")


def output_language(code: str) -> str:
    """Appended to the analysis / report / career / suggestion prompts."""
    if code == DEFAULT_LANG or code not in LANGUAGES:
        return ""
    L = LANGUAGES[code]
    return (f"\nLANGUAGE: Write every string value in {L['name']}: {L['style']} EXCEPTION: every 'quote' field is copied exactly as "
            f"the student said it, in whatever language or script they used. Career and field names (Data Science, Machine Learning, "
            f"Artificial Intelligence, Data Analytics, Business Intelligence and so on) stay in English so they are recognisable.")


# ---------------- career discovery ----------------
CAREER_RULES = """

CAREER DISCOVERY (when the student names a field, subject or career they want to pursue, for example Data Science, medicine, law, design or economics)
- Act like an experienced career counsellor for ONE turn about that field: in 2-3 simple sentences explain what the field actually involves and what people in it do day to day; then name 2-3 closely related paths and how each differs, one short phrase each (for Data Science: Machine Learning builds systems that learn from data, Artificial Intelligence creates intelligent systems, Data Analytics helps businesses decide using information); then ask ONE question about what they actually enjoy (for example analysing information, building intelligent systems, predicting outcomes, or solving business problems) or what experience sparked the interest.
- That one turn may be up to 90 words; every other turn stays short. Explain each field only once.
- Afterwards connect the interest to their own story: which experience influenced it, what they enjoyed doing, the skills and values involved, and what they hope to achieve. That is what the essay needs.
- Never tell them they are suited or unsuited to a career, never invent experiences, and do not lecture: it is a conversation."""

# Field names (English terms are common in Hindi and Hinglish speech too). Used to nudge the typed chat on that turn.
_FIELDS = [
    "data science", "data scientist", "data analytics", "data analyst", "machine learning", "artificial intelligence", "deep learning",
    "business intelligence", "computer science", "software engineering", "software developer", "cyber security", "cybersecurity",
    "robotics", "medicine", "doctor", "law", "lawyer", "economics", "finance", "accounting", "business", "management", "entrepreneurship",
    "psychology", "architecture", "design", "biotechnology", "biology", "physics", "chemistry", "mathematics", "statistics",
    "journalism", "marketing", "engineering", "film", "music", "teaching", "nursing", "pharmacy", "astronomy", "neuroscience",
    "डेटा साइंस", "मशीन लर्निंग", "आर्टिफिशियल इंटेलिजेंस",
]
_SPECIFIC = set(_FIELDS[:16]) | {"डेटा साइंस", "मशीन लर्निंग", "आर्टिफिशियल इंटेलिजेंस", "neuroscience", "biotechnology"}
_AI = re.compile(r"(?<![a-z])(ai|ml)(?![a-z])", re.I)
# Words of intent, so "a music festival" or "a business trip" is not read as a career choice.
_INTENT = re.compile(r"interest|passion|want to|wanna|hope to|plan to|dream|career|become|future|study|studying|major|pursue|"
                     r"field|job|work in|banna|banana|padhna|padhai|karna chahta|karna chahti|chahta|chahti|पढ़|बनना|रुचि|करियर", re.I)


def career_mention(text: str) -> Optional[str]:
    """The field of study / career a student says they want to pursue, if any."""
    t = " " + str(text or "").lower() + " "
    intent = bool(_INTENT.search(t))
    for f in _FIELDS:
        if re.search(rf"(?<![a-z]){re.escape(f)}(?![a-z])", t) and (f in _SPECIFIC or intent):
            return f
    m = _AI.search(t)
    if m and intent:
        return {"ai": "artificial intelligence", "ml": "machine learning"}[m.group(1).lower()]
    return None


def career_turn(field: str) -> str:
    return (f"\n\nTHIS TURN: the student just named an interest in \"{field}\". Give the CAREER DISCOVERY turn now: explain {field} simply, "
            "name 2-3 related paths and how they differ, then ask one question about what they enjoy or what sparked the interest.")
