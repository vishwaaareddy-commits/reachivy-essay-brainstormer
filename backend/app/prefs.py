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


# How Ivy opens in a language, so the greeting itself follows the student's choice (English needs no example).
OPENING_EXAMPLE = {
    "hinglish": ("Hi! Main Ivy hoon. Hum 8-10 minutes baat karenge. Aap chahein toh kabhi bhi 'let's finish' bolkar conversation "
                 "end kar sakte hain. Main aapki personal story samajhne aur aapko career options explore karne mein help karungi. "
                 "Toh pehle batao, abhi aap kya padh rahe ho aur aapko kis subject ya activity mein sabse zyada interest hai?"),
    "hi": ("नमस्ते! मैं Ivy हूँ। हम लगभग 8-10 minutes बात करेंगे, और आप कभी भी 'let's finish' बोलकर बात खत्म कर सकते हैं। मैं आपकी "
           "personal story समझने और career options explore करने में मदद करूँगी। तो पहले बताइए, अभी आप क्या पढ़ रहे हैं और आपको किस "
           "subject या activity में सबसे ज़्यादा मज़ा आता है?"),
}


def coach_language_head(code: str, opening: bool = False) -> str:
    """Put FIRST in Ivy's instructions: the realtime voice model weighs the start most, and the rules below are in English."""
    if code == DEFAULT_LANG or code not in LANGUAGES:
        return ""
    L = LANGUAGES[code]
    text = (f"LANGUAGE (most important rule): the student chose {L['name']}. Everything you say or write, including the greeting, "
            f"every question, follow-up, acknowledgement, career suggestion, explanation and the closing, must be in {L['name']}: "
            f"{L['style']} The rest of these instructions are written in English only for convenience; never answer in plain "
            f"English because of that.\n\n")
    if opening and code in OPENING_EXAMPLE:
        text += f"Your opening in {L['name']} should sound like this (use the student's name if given): \"{OPENING_EXAMPLE[code]}\"\n\n"
    return text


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

CAREER GUIDANCE (in stage 2 whenever the student mentions a course, subject, activity, skill or career, for example BCA, biology, maths, drawing, coding, debating, medicine or "I like helping people"; in stage 1 only when they say they want or are interested in a particular course or career)
- Act like a knowledgeable career counsellor, not just an interviewer. In one turn: a short warm reaction; one or two sentences on what that course or field leads to; then suggest 3 to 6 relevant directions (fewer is better than a long list), each with a few words on what it involves or why it might fit what they said; then ask ONE question: which of these interests them, or whether they would like to hear what one involves.
- Examples of good suggestions (adapt, never recite): BCA -> web and app development, data analytics, cybersecurity, cloud computing, artificial intelligence, UI/UX design. Biology -> medicine, biotechnology, neuroscience, pharmacy, environmental science. Maths -> data science, engineering, economics, actuarial or quantitative finance. Creativity or art -> design, architecture, media and film, animation, creative technology. Helping people -> psychology, teaching, social work, healthcare, public policy.
- Fit the suggestions to their level (a school student exploring, not a graduate), and include one or two good options they might not know about.
- In a typed chat you may put the options on separate short lines starting with "- " (plain text: no bold, no asterisks, no headings); in a voice call say them as one natural sentence.
- These are SUGGESTIONS, not conclusions: never say they are suited or unsuited to something based on one answer, and keep what they said they like separate from what you suggested. Treat an option as their interest only once they say so.
- A guidance turn may be up to 110 words; other turns stay short. Do not repeat the same list later: build on what they picked.
- Afterwards connect the interest to their story where it fits: which experience sparked it, what they enjoyed doing, and what they hope to achieve."""

# Courses, subjects, activities and careers (English terms are common in Hindi and Hinglish speech too). A mention, with
# a sign that the student likes or wants it, nudges a guidance turn in the typed chat.
_FIELDS = [
    "data science", "data scientist", "data analytics", "data analyst", "machine learning", "artificial intelligence", "deep learning",
    "business intelligence", "computer science", "software engineering", "software developer", "cyber security", "cybersecurity",
    "bca", "mca", "b.tech", "btech", "b.com", "bcom", "bba", "mbbs", "b.sc", "bsc", "b.des", "llb", "chartered accountancy",
    "robotics", "medicine", "doctor", "law", "lawyer", "economics", "finance", "accounting", "accounts", "commerce", "business",
    "management", "entrepreneurship", "psychology", "architecture", "design", "biotechnology", "biology", "physics", "chemistry",
    "mathematics", "maths", "math", "statistics", "computers", "coding", "programming", "journalism", "marketing", "engineering",
    "film", "music", "art", "drawing", "painting", "photography", "writing", "history", "political science", "sociology",
    "teaching", "nursing", "pharmacy", "astronomy", "neuroscience", "sports", "animation", "fashion",
    "डेटा साइंस", "मशीन लर्निंग", "आर्टिफिशियल इंटेलिजेंस",
]
# Named courses and specialised fields count even without an intent word ("I'm doing BCA").
_SPECIFIC = set(_FIELDS[:27]) | {"डेटा साइंस", "मशीन लर्निंग", "आर्टिफिशियल इंटेलिजेंस", "neuroscience", "biotechnology"}
_AI = re.compile(r"(?<![a-z])(ai|ml)(?![a-z])", re.I)
# A clear wish to study or work in something (not just liking a subject): enough for guidance even in stage 1.
# "Studying commerce" describes the present, not a wish, so it is not here ("want to study" is, through "want to").
_WANTS = re.compile(r"interest|want to|wanna|hope to|plan to|dream|career|become|pursue|major in|apply for|"
                    r"banna|banana|padhna|karna chahta|karna chahti|बनना|करियर|रुचि", re.I)
# Signs of interest, so "a music festival" or "a business trip" is not read as a career interest.
_INTENT = re.compile(r"interest|passion|want to|wanna|hope to|plan to|dream|career|become|future|study|studying|major|pursue|"
                     r"field|job|work in|like|love|enjoy|favou?rite|good at|into |fascinat|curious|"
                     r"banna|banana|padhna|padhai|karna chahta|karna chahti|chahta|chahti|pasand|achha lagta|पढ़|बनना|रुचि|करियर|पसंद", re.I)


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


def wants_career(text: str, field: str) -> bool:
    """A named course/specialised field, or a clear wish to study or work in it ("I like maths" alone is not)."""
    return field in _SPECIFIC or bool(_WANTS.search(str(text or "")))


def career_turn(field: str) -> str:
    return (f"\n\nTHIS TURN: the student just mentioned \"{field}\". Give a CAREER GUIDANCE turn now: react warmly, say briefly what it "
            "can lead to, suggest 3 to 6 relevant directions with a few words each on why they might fit, then ask which interests them most.")
