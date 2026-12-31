"""Interview analysis and the Essay Strategy Report: prompts and normalisers (no database, no HTTP).

Both are stored in the existing answers JSON ("_analysis", "_report"), so no schema change is needed.
Everything shown as the student's own is checked against their actual words (ai.grounded); anything else is labelled.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import ai, config

REPORT_VERSION = 2
DIRECTION_KEYS = ("opening", "narrative", "key_message", "college_connection", "closing")


def as_list(v) -> list:
    return v if isinstance(v, list) else ([v] if v else [])


def _pq(item):
    if isinstance(item, dict):
        return str(item.get("point") or item.get("text") or "").strip(), str(item.get("quote") or "").strip()
    bare = str(item or "").strip()
    return bare, ""


def _with_quote(point: str, quote: str, sources: List[str]) -> str:
    """Point plus the student's own words when they really said them; otherwise flagged for confirmation."""
    if not point:
        return ""
    if quote and ai.grounded(quote, sources):
        return point if ai.norm(point) == ai.norm(quote) else f"{point} (you said: \u201c{quote}\u201d)"
    return f"To confirm: {point}"


def _clip(v: Any, n: int) -> str:
    return str(v or "").strip()[:n]


# ---------------------------------------------------------------- analysis (Stage B)
ANALYSIS_PROMPT = (
    "You analyse a short college-essay interview between Ivy (coach) and a Student. Use ONLY what the STUDENT said; coach lines are "
    "never facts. Never invent or flatter. The student reads this: address them as 'you', never as 'the student'. Be brief: every "
    "string is one short sentence or a few words. "
    "Return JSON {\"summary\": string (2-3 sentences naming the actual experience and what the student did), "
    "\"experiences\": [{\"point\": string, \"quote\": string}] (important personal experiences), "
    "\"stories\": [{\"title\": string (3-6 words), \"point\": string (a specific moment that could be told as a scene), \"quote\": string}], "
    "\"traits\": [{\"trait\": string (a character trait, 1-3 words), \"source\": \"said\"|\"inferred\", \"quote\": string}], "
    "\"values\": [same shape as traits, for what the student cares about], "
    "\"skills\": [same shape as traits, for abilities shown by something they did], "
    "\"perspectives\": [{\"point\": string, \"quote\": string}], "
    "\"lessons\": [{\"point\": string, \"quote\": string}], "
    "\"themes\": [{\"title\": string (under 10 words), \"why\": string (one sentence naming the moments it rests on)}] (2 or 3 potential essay themes), "
    "\"strongest_theme\": string (one hedged sentence), \"theme_reason\": string (one sentence naming the specific moments), "
    "\"future\": {\"point\": string (how the experience could connect to what they want to pursue, hedged), \"quote\": string (the "
    "student's own words about their interests or future, or empty)}}. "
    "Every 'quote' must be copied WORD FOR WORD from a STUDENT message (a short continuous stretch). Use empty arrays when the "
    "student has not said it. At most 4 items per list."
)


def build_analysis(raw: dict, sources: List[str]) -> Dict:
    def items(key):
        out = []
        for it in as_list(raw.get(key))[:6]:
            point, quote = _pq(it)
            if not point or not quote or not ai.grounded(quote, sources):
                continue  # an unverifiable "fact" is not shown as one
            title = _clip(it.get("title"), 80) if isinstance(it, dict) else ""
            out.append({"text": point[:300], "said": True, "quote": quote[:300], "title": title})
        return out[:4]

    def named_items(key):
        """Traits, values, skills: each must rest on the student's words; 'said' only if they used the word themselves."""
        out = []
        for t in as_list(raw.get(key))[:6]:
            if not isinstance(t, dict):
                continue
            label = t.get("trait") or t.get("name") or t.get("value") or t.get("skill")
            quote = str(t.get("quote") or "").strip()
            if not label or not ai.grounded(quote, sources):
                continue
            named = t.get("source") == "said" and ai.norm(str(label)) in ai.norm(quote)
            out.append({"text": _clip(label, 80), "said": named, "quote": quote[:300]})
        return out[:4]

    themes = [{"title": _clip(t.get("title"), 140), "why": _clip(t.get("why"), 300)}
              for t in as_list(raw.get("themes"))[:3] if isinstance(t, dict) and t.get("title")]
    point, quote = _pq(raw.get("future"))
    said = bool(quote) and ai.grounded(quote, sources)
    return {
        "version": 2,
        "summary": _clip(raw.get("summary"), 800),
        "experiences": items("experiences"),
        "stories": items("stories"),
        "lessons": items("lessons"),
        "traits": named_items("traits"),
        "values": named_items("values"),
        "skills": named_items("skills"),
        "perspectives": items("perspectives"),
        "themes": themes,
        "strongest_theme": _clip(raw.get("strongest_theme"), 400),
        "theme_reason": _clip(raw.get("theme_reason"), 400),
        "future": {"text": point[:300], "said": said, "quote": quote[:300] if said else ""} if point else None,
    }


def mock_analysis(answers: Dict[str, str]) -> Dict:
    g = lambda k: (answers.get(k) or "").strip()
    one = lambda k: [{"text": g(k)[:300], "said": True, "quote": "", "title": ""}] if g(k) else []
    theme = "[MOCK] " + (g("learned") or "Growth through challenge")
    return {
        "version": 2,
        "summary": "[MOCK] " + (g("experience") or "No experience captured yet."),
        "experiences": one("experience"), "stories": one("challenge"), "lessons": one("learned"),
        "traits": one("values"), "values": [], "skills": one("skills"), "perspectives": one("perspective"),
        "themes": [{"title": theme, "why": "[MOCK] Mock mode does not assess themes."}],
        "strongest_theme": theme, "theme_reason": "",
        "future": {"text": g("future")[:300], "said": True, "quote": ""} if g("future") else None,
    }


# ---------------------------------------------------------------- report (Stage C)
REPORT_PROMPT = (
    "You are an honest admissions-essay strategist writing a professional Essay Strategy Report for THIS student, from their "
    "interview. You help them develop their OWN essay: never write essay sentences or a submission-ready draft. "
    "Use ONLY the student's own words and the strategy below. Never invent experiences, achievements, emotions, values, motives, "
    "ambitions or facts about any college. Every sentence must be specific to this student's story; if it could appear in another "
    "student's report, rewrite it with their people, places, actions and words, or omit it. The student reads this report: in every field address them as 'you', never as 'the student'.\n"
    "QUOTES: every 'quote' must be copied WORD FOR WORD from one STUDENT message (a short continuous stretch). 'said' means the "
    "student stated it; anything you concluded is 'inferred'.\n"
    "CONCISE, NO REPETITION: the report should read in a few minutes. Every 'quote' is the shortest stretch of the student's "
    "words that proves its point (ideally under 15 words); keep giving one for every point (unquoted points are treated as "
    "unconfirmed), and the app shows a repeated quote only once. Every list item must add something new: never restate an "
    "item from another list or field. "
    "Leave a list empty rather than pad it, and never write an item saying something is absent or not identified. Lengths: "
    "summary 2-3 sentences; each experience, theme description, direction field and section guidance 1-2 sentences; 1-3 "
    "details per section. 'missing' (up to 4) = facts still needed; 'improvements' (up to 3) = writing advice that does not "
    "repeat 'missing'; 'to_gather' (0-2 per section) = only facts for that section not already in 'missing'.\n"
    "Return JSON: {"
    "\"summary\": string (executive summary of the interview, 3-5 sentences), "
    "\"experiences\": [{\"title\": string, \"what_happened\": string, \"role\": string (what the student did), \"quote\": string}], "
    "\"lessons\": [{\"point\": string, \"quote\": string}], "
    "\"turning_points\": [{\"point\": string, \"quote\": string}], "
    "\"traits\": [{\"trait\": string (character), \"source\": \"said\"|\"inferred\", \"quote\": string, \"how\": string (the action that shows it)}], "
    "\"values\": [same shape as traits, for what the student cares about], "
    "\"skills\": [same shape as traits, for abilities shown by something they did], "
    "\"perspectives\": [{\"point\": string (how the student sees something differently), \"quote\": string}], "
    "\"themes\": [{\"title\": string, \"description\": string (hedged, tied to specific moments), "
    "\"strength\": \"strong\"|\"promising\"|\"needs development\"}] (2 to 4), "
    "\"recommended\": {\"theme\": string (a short title for the angle), \"story\": string (the main story in 2 sentences, stated facts only), "
    "\"why\": string (why it answers THIS prompt best, naming specific moments), \"message\": string (the central message, one sentence)}, "
    "\"direction\": {\"opening\": string (which real moment to open on and why; advice, not an essay sentence), "
    "\"narrative\": string (how the story should move from that moment to the change), "
    "\"key_message\": string (the one idea a reader should leave with), "
    "\"college_connection\": string (how to link to the college using only what the student said; say what to research if they said little; "
    "if they named a field or career they want to pursue, connect the story to it here and in 'closing': why it matters to them and "
    "which experience sparked it, using only their words), "
    "\"closing\": string (what reflection to end on)}, "
    "\"missing\": [string] (specific information still missing or weak, most important first), "
    "\"improvements\": [string] (concrete suggestions: kinds of detail to add, what to reflect on), "
    "\"allocation_reason\": string (one sentence: why the words are split this way for THIS story), "
    "\"sections\": [{\"words\": integer (words for this section: give more to the parts where this student has the richest material; the five "
    "must add up to the word limit), \"guidance\": string (what to cover in this part of THIS student's essay, scoped to its word budget), "
    "\"details\": [{\"point\": string, \"quote\": string}], \"to_gather\": [string]}] (exactly 5, in order), "
    "\"recommendations\": [string] (3 to 5 final recommendations that do not repeat the direction or improvements)}. "
    "Section order, with typical word budgets to adjust from: "
)


def sections_instruction(titles: List[str], words: List[int]) -> str:
    return ", ".join(f"{t} ({w} words)" for t, w in zip(titles, words)) + (
        ". Opening: one real moment as the hook. Life experience: what happened, the student's decisions, the turning point. "
        "Character and values: each tied to an action they described. College connection: only what the student said about the "
        "college and their goals; list research still needed and claim no college features they did not mention. "
        "Closing reflection: their own reflection and ambitions."
    )


def fit_words(proposed: list, limit: int, default: List[int]) -> List[int]:
    """The model's story-based split, forced to total exactly `limit` with no section below 10% or above 35% of it.
    Anything unusable (missing, not numbers, zero) falls back to the default split."""
    try:
        want = [float(x) for x in proposed]
        if len(want) != len(default) or min(want) <= 0:
            return list(default)
        scale = limit / sum(want)
        low, high = max(1, round(limit * 0.10)), round(limit * 0.35)
        out = [min(high, max(low, int(w * scale))) for w in want]
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return list(default)
    order = sorted(range(len(out)), key=lambda i: -want[i])
    while sum(out) != limit:
        step = 1 if sum(out) < limit else -1
        for i in order:
            if sum(out) != limit and low <= out[i] + step <= high:
                out[i] += step
    return out


# ---------------------------------------------------------------- concise reports
_QUOTED = re.compile(r"\s*\(you said: \u201c(?P<q>[^\u201d]+)\u201d\)")
_FILLER = re.compile(r"\b(does not|doesn't|did not|didn't) (identify|mention|describe|specify|name|say)\b|"
                     r"\bno (single|clear|distinct|separate|specific) (moment|turning point|event)\b|\bnot (yet )?(identified|specified)\b", re.I)
_STOP = set("a an and are as at be but by for from had has have he her his i in is it its me my of on or our she so that the their "
            "them they this to was we were what when which who with you your if into than then there these those about s".split())


def _words(text: str) -> set:
    return {w for w in re.findall(r"[^\W_]+", str(text).lower()) if w not in _STOP}


def similar(a: str, b: str, threshold: float = 0.6) -> bool:
    """Two items say much the same thing: most content words of the shorter one are in the other."""
    x, y = _words(a), _words(b)
    if min(len(x), len(y)) < 3:
        return ai.norm(a) == ai.norm(b)
    return len(x & y) / min(len(x), len(y)) >= threshold


def dedupe_quotes(report: Dict) -> Dict:
    """Show each of the student's quotes once, the first time it appears in reading order (the PDF's order).
    Only the repeated '(you said: "...")' is dropped: every point stays. Insight evidence is never removed."""
    seen: List[str] = []

    def known(q: str) -> bool:
        n = ai.norm(q)
        return any(n in s or s in n for s in seen)

    def note(q: str):
        if q:
            seen.append(ai.norm(q))

    def strip(text: str) -> str:
        def repl(m):
            if known(m["q"]):
                return ""
            note(m["q"])
            return m.group(0)
        return _QUOTED.sub(repl, str(text or ""))

    for key in ("traits", "values", "skills"):  # evidence for inferences: always kept, and claims its quote first
        for item in report.get(key) or []:
            m = re.search(r"Evidence:\s*\u201c([^\u201d]+)\u201d", str(item))
            note(m.group(1) if m else "")
    for key in ("perspectives", "experiences", "lessons", "turning_points"):
        report[key] = [strip(x) for x in report.get(key) or []]
    for sec in report.get("structure") or []:
        sec["details"] = [strip(x) for x in sec.get("details") or []]
    return report


def tidy_report(report: Dict) -> Dict:
    """Concise generated report: no filler items, no near-duplicates, no question asked in three places, quotes once."""
    def unique(items, against=(), filler=False):
        out = []
        for x in items:
            x = str(x).strip()
            if x and not (filler and _FILLER.search(x)) and not any(similar(x, y) for y in [*against, *out]):
                out.append(x)
        return out

    for key in ("experiences", "lessons", "turning_points", "perspectives"):
        report[key] = unique(report.get(key) or [], filler=True)
    for key in ("recommendations", "missing"):
        report[key] = unique(report.get(key) or [])
    for key in ("traits", "values", "skills"):  # the same evidence twice in one list adds nothing
        out, quotes = [], []
        for x in report.get(key) or []:
            m = re.search(r"Evidence:\s*\u201c([^\u201d]+)\u201d", str(x))
            q = ai.norm(m.group(1)) if m else ""
            if q and any(q in o or o in q for o in quotes):
                continue
            quotes.append(q)
            out.append(x)
        report[key] = out
    report["improvements"] = unique(report.get("improvements") or [], report["missing"])
    asked = list(report["missing"])
    for sec in report.get("structure") or []:
        sec["details"] = unique(sec.get("details") or [])
        sec["to_gather"] = unique(sec.get("to_gather") or [], asked)
        asked += sec["to_gather"]
    return dedupe_quotes(report)


def build_report(raw: dict, s, sources: List[str], titles: List[str], words: List[int], seen: str, strategy_id) -> Dict:
    def lines(key):
        out = []
        for it in as_list(raw.get(key))[:8]:
            point, quote = _pq(it)
            line = _with_quote(point, quote, sources)
            if line:
                out.append(line)
        return out

    def insights(key):
        out = []
        for t in as_list(raw.get(key))[:8]:
            if not isinstance(t, dict):
                continue
            label = t.get("trait") or t.get("name") or t.get("value") or t.get("skill")
            quote = str(t.get("quote") or "").strip()
            if not label or not ai.grounded(quote, sources):
                continue  # must rest on something the student really said
            named = t.get("source") == "said" and ai.norm(str(label)) in ai.norm(quote)
            tag = "you named this" if named else "Ivy\u2019s inference"
            out.append(f"{_clip(label, 80)} [{tag}]: {_clip(t.get('how'), 300)} Evidence: \u201c{quote}\u201d")
        return out

    experiences = []
    for e in as_list(raw.get("experiences"))[:5]:
        if not isinstance(e, dict) or not (e.get("title") or e.get("what_happened")):
            continue
        body = " ".join(x for x in (_clip(e.get("what_happened"), 500), ("Your role: " + _clip(e.get("role"), 400)) if e.get("role") else "") if x)
        experiences.append(_with_quote(f"{_clip(e.get('title'), 120)}: {body}".strip(": "), str(e.get("quote") or ""), sources))
    themes = []
    for t in as_list(raw.get("themes"))[:4]:
        if isinstance(t, dict) and t.get("title"):
            st = t.get("strength") if t.get("strength") in ("strong", "promising", "needs development") else "promising"
            themes.append({"title": _clip(t["title"], 140), "description": _clip(t.get("description"), 500), "strength": st})
    rec = raw.get("recommended") if isinstance(raw.get("recommended"), dict) else {}
    way = raw.get("direction") if isinstance(raw.get("direction"), dict) else {}
    got = [g if isinstance(g, dict) else {} for g in as_list(raw.get("sections"))[:len(titles)]]
    got += [{}] * (len(titles) - len(got))
    proposed = [g.get("words") for g in got]
    split = fit_words(proposed, s.word_limit, words)
    structure = []
    for title, w, g in zip(titles, split, got):
        details, gather = [], [str(x)[:300] for x in as_list(g.get("to_gather"))][:6]
        for it in as_list(g.get("details")):
            point, quote = _pq(it)
            if point and quote and ai.grounded(quote, sources):
                details.append(_with_quote(point, quote, sources))
            elif point:
                gather.append(f"Confirm before using: {point[:200]}")
        structure.append({"title": title, "words": w, "guidance": _clip(g.get("guidance"), 700), "details": details[:6], "to_gather": gather[:6]})
    return _finish(tidy_report({
        "summary": _clip(raw.get("summary"), 1200),
        "experiences": [x for x in experiences if x],
        "lessons": lines("lessons"), "turning_points": lines("turning_points"),
        "traits": insights("traits"), "values": insights("values"), "skills": insights("skills"),
        "perspectives": lines("perspectives"),
        "themes": themes,
        "recommended": {"theme": _clip(rec.get("theme"), 300), "why": _clip(rec.get("why"), 800),
                        "story": _clip(rec.get("story"), 800), "message": _clip(rec.get("message"), 500)},
        "direction": {k: _clip(way.get(k), 800) for k in DIRECTION_KEYS},
        "allocation_reason": _clip(raw.get("allocation_reason"), 400) if split != list(words) else "",
        "missing": [str(x)[:300] for x in as_list(raw.get("missing"))][:8],
        "improvements": [str(x)[:300] for x in as_list(raw.get("improvements"))][:8],
        "structure": structure,
        "recommendations": [str(x)[:400] for x in as_list(raw.get("recommendations"))][:6],
    }), s, seen, strategy_id)


# ---------------------------------------------------------------- career interest & suitability
CAREER_NOTE = ("Interest alignment estimated by Ivy from what you said in the interview. It is not a validated aptitude test "
               "or a prediction of success.")
CAREER_PROMPT = (
    "You are an honest career counsellor reviewing a short interview with a high-school student. Use ONLY what the STUDENT said "
    "(coach lines are never facts). Never invent interests, experiences, grades or achievements. The student reads this: address "
    "them as 'you'.\n"
    "During the interview the coach also SUGGESTED career options. A suggested option is the student's interest only if the student "
    "then said they liked or wanted it; otherwise it can appear at most as an alternative to explore, with basis 'inferred'.\n"
    "Estimate how well a few career paths align with the interests, activities and motivations the student ACTUALLY described. "
    "This is interest alignment from one conversation, not aptitude: never claim they are suited or unsuited. Spread the scores "
    "honestly (do not give every path a high score); weaker evidence means a lower score and 'inferred' basis. If they named no "
    "field at all, return interest_stated false, empty paths, and say in to_explore what to ask.\n"
    "Every 'quote'/'evidence' must be copied WORD FOR WORD from one STUDENT message (a short continuous stretch), or be empty.\n"
    "Return JSON {\"interest_stated\": boolean, \"primary\": {\"name\": string (the field they named, in English), \"quote\": string}, "
    "\"paths\": [{\"name\": string (in English), \"score\": integer 0-100, \"reason\": string (one sentence naming the evidence), "
    "\"evidence\": string, \"basis\": \"said\"|\"inferred\"}] (3 to 5 paths: their primary interest first, then the most relevant "
    "related or alternative paths, for example Data Science, Machine Learning, Artificial Intelligence, Data Analytics, Business "
    "Intelligence for a Data Science interest), "
    "\"strengths\": [{\"point\": string, \"quote\": string}] (strengths and interests they showed that support the match), "
    "\"develop\": [string] (skills or knowledge to build, specific to the paths), \"recommended\": string (a hedged recommended "
    "direction, 1-2 sentences), \"alternatives\": [string] (other paths worth exploring, each with a short reason), "
    "\"next_steps\": [string] (practical steps for a high-school student: courses, clubs, reading, people to talk to), "
    "\"projects\": [string] (2-3 beginner projects tied to their own interests), \"to_explore\": [string] (open questions that "
    "would sharpen the picture), \"confidence\": \"preliminary\"|\"developing\"|\"well_supported\"}."
)


def build_career(raw: dict, sources: List[str]) -> Optional[Dict]:
    """Normalise the model's career analysis: real quotes only, scores clamped and sorted, honest confidence."""
    if not isinstance(raw, dict):
        return None
    paths, grounded_n = [], 0
    for p in as_list(raw.get("paths"))[:6]:
        if not isinstance(p, dict) or not str(p.get("name") or "").strip():
            continue
        try:
            score = max(0, min(100, int(round(float(p.get("score"))))))
        except (TypeError, ValueError):
            continue
        ev = str(p.get("evidence") or "").strip()
        said = bool(ev) and ai.grounded(ev, sources)
        grounded_n += said
        paths.append({"name": _clip(p["name"], 80), "score": score, "reason": _clip(p.get("reason"), 400),
                      "evidence": ev[:300] if said else "", "basis": "said" if said and p.get("basis") == "said" else "inferred"})
    paths.sort(key=lambda x: -x["score"])
    point, quote = _pq(raw.get("primary") if isinstance(raw.get("primary"), dict) else {})
    name = _clip((raw.get("primary") or {}).get("name") if isinstance(raw.get("primary"), dict) else "", 80) or point
    primary = {"name": name, "said": bool(quote) and ai.grounded(quote, sources), "quote": quote[:300] if quote and ai.grounded(quote, sources) else ""}
    stated = bool(raw.get("interest_stated")) and bool(name)
    lines = lambda k, n=6, m=300: [str(x).strip()[:m] for x in as_list(raw.get(k)) if str(x).strip()][:n]
    strengths = [x for x in (_with_quote(*_pq(it), sources) for it in as_list(raw.get("strengths"))[:6]) if x]
    confidence = raw.get("confidence") if raw.get("confidence") in ("preliminary", "developing", "well_supported") else "preliminary"
    if grounded_n + primary["said"] < 2:
        confidence = "preliminary"  # too little of the student's own evidence for anything stronger
    if not stated and not paths:
        return {"status": "insufficient", "primary": None, "paths": [], "strengths": [], "develop": [], "recommended": "",
                "alternatives": [], "next_steps": [], "projects": [], "to_explore": lines("to_explore", 4) or
                ["What subjects or activities do you enjoy most, and what do you imagine doing after school?"], "note": CAREER_NOTE}
    return {"status": confidence, "primary": primary if name else None, "paths": paths[:5], "strengths": strengths,
            "develop": lines("develop"), "recommended": _clip(raw.get("recommended"), 600), "alternatives": lines("alternatives", 5),
            "next_steps": lines("next_steps"), "projects": lines("projects", 4), "to_explore": lines("to_explore", 4), "note": CAREER_NOTE}


def mock_career(s) -> Dict:
    return {"status": "insufficient", "primary": None, "paths": [], "strengths": [], "develop": [], "recommended": "",
            "alternatives": [], "next_steps": [], "projects": [], "to_explore": ["[MOCK] Mock mode does not analyse career interests."],
            "note": CAREER_NOTE}


def mock_report(s, titles, words, seen, strategy_id) -> Dict:
    a = s.answers or {}
    g = lambda k: (a.get(k) or "").strip()
    one = lambda k: [g(k)] if g(k) else []
    src = [g("experience"), g("challenge"), g("values"), g("college"), g("future")]
    return _finish({
        "summary": "[MOCK] " + (g("experience") or "No experience captured."),
        "experiences": one("experience"), "lessons": one("learned"), "turning_points": one("challenge"),
        "traits": one("values"), "values": [], "skills": one("skills"), "perspectives": one("perspective"),
        "direction": {k: "[MOCK] Mock mode does not write guidance." for k in DIRECTION_KEYS}, "allocation_reason": "",
        "themes": [{"title": "[MOCK] " + (g("learned") or "Growth through challenge"), "description": "", "strength": "promising"}],
        "recommended": {"theme": "[MOCK] " + (g("learned") or "Growth through challenge"), "why": "[MOCK] Mock mode does not assess this.",
                        "story": "[MOCK] " + g("experience"), "message": "[MOCK] " + g("perspective")},
        "missing": [d for k, d in config.ANSWER_KEYS if not g(k)],
        "improvements": ["[MOCK] Add a specific moment, what you did, and what happened next."],
        "structure": [{"title": t, "words": w, "guidance": f"[MOCK] Cover: {src[i] or 'add details in the review step'}",
                       "details": [src[i]] if src[i] else [], "to_gather": []} for i, (t, w) in enumerate(zip(titles, words))],
        "recommendations": ["[MOCK] Connect each section to the next with a sentence about what changed."],
    }, s, seen, strategy_id)


def _finish(body: Dict, s, seen: str, strategy_id) -> Dict:
    body.update(
        version=REPORT_VERSION,
        id=uuid.uuid4().hex,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        edited=False,
        seen=seen,
        strategy_id=strategy_id,
        total_words=sum(x["words"] for x in body["structure"]),
        profile={"student_name": s.student_name, "college": s.college, "prompt": s.prompt, "word_limit": s.word_limit},
    )
    return body
