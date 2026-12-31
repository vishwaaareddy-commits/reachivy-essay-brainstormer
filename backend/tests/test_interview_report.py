"""Interview stopping, suggestions, analysis, report generation, editing and PDF download.
FAKE model and a throwaway SQLite database: no network, no API key. Run from backend/:  python -m unittest discover tests -v
"""
import asyncio
import base64
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=f"sqlite:///{_tmp}/test2.db", OPENROUTER_API_KEY="test-not-a-real-key",
                  OPENAI_API_KEY="", AI_REQUESTS_PER_MINUTE="1000")
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi.testclient import TestClient  # noqa: E402
from reportlab import rl_config  # noqa: E402

rl_config.pageCompression = 0  # keep PDF text streams readable so tests can look for the real text

from app import ai, interview, main, report as reportlib, report_pdf, voice  # noqa: E402
from app.db import BSession, SessionLocal, init_db  # noqa: E402
from conversations import MANALI, MANALI_FULL, ROBOTICS  # noqa: E402

init_db()
# The key-budget check is a real HTTP call: keep the whole suite offline (individual tests replace this stub).
mock.patch.object(voice, "_fetch_key_info", return_value=None).start()
client = TestClient(main.app)
PROMPT = "How has your life experience contributed to your personal story and what you want to pursue at this college?"
KEYS = ["experience", "challenge", "learned", "character", "perspective", "college", "future"]
REAL = "I asked him if I could list his homestay online"


def new_session(conv, name="Asha Rao", limit=350):
    sid = client.post("/api/sessions", json={"student_name": name, "college": conv["college"], "prompt": PROMPT, "word_limit": limit}).json()["id"]
    for role, content in conv["turns"]:
        client.post(f"/api/sessions/{sid}/messages", json={"role": role, "content": content})
    return sid


def say(sid, text):
    client.post(f"/api/sessions/{sid}/messages", json={"role": "student", "content": text})


def load(sid):
    with SessionLocal() as db:
        s = db.get(BSession, sid)
        _ = list(s.messages)  # load before detaching
        db.expunge(s)
        return s


def pdf_text(pdf: bytes) -> str:
    """The text a PDF reader would extract: content-stream strings decoded through each font's ToUnicode map.
    (Embedded TrueType text is stored as glyph codes, so searching the raw bytes no longer works.)"""
    import re
    import zlib
    objs = {int(m[1]): m[2] for m in re.finditer(rb"(\d+) 0 obj\s*(.*?)endobj", pdf, re.S)}

    def stream(body):
        m = re.search(rb"stream\r?\n(.*?)\r?\n?endstream", body, re.S)
        data = m[1] if m else b""
        if not data or b"/Subtype /Image" in body or b"/ASCII85Decode" in body:
            return b""  # pictures (the logo) hold no text
        try:
            return zlib.decompress(data) if b"/FlateDecode" in body else data
        except zlib.error:
            return b""

    cmaps = {}
    for name, num in re.findall(rb"/(F[\w+]+) (\d+) 0 R", pdf):
        font = objs.get(int(num), b"")
        ref = re.search(rb"/ToUnicode (\d+) 0 R", font)
        if not ref:
            cmaps[name] = None  # a built-in font: WinAnsi
            continue
        cmap, text = {}, stream(objs[int(ref[1])])
        for a, u in re.findall(rb"<([0-9A-Fa-f]{2})>\s*<([0-9A-Fa-f]{4,})>", text):
            cmap[int(a, 16)] = bytes.fromhex(u.decode()).decode("utf-16-be")
        for a, b, u in re.findall(rb"<([0-9A-Fa-f]{2})>\s*<([0-9A-Fa-f]{2})>\s*<([0-9A-Fa-f]{4,})>", text):
            first = int(u, 16)
            for i, code in enumerate(range(int(a, 16), int(b, 16) + 1)):
                cmap[code] = chr(first + i)
        cmaps[name] = cmap

    def unescape(s: bytes) -> bytes:
        out, i = bytearray(), 0
        while i < len(s):
            c = s[i]
            if c == 0x5C and i + 1 < len(s):  # backslash
                n = s[i + 1:i + 2]
                if n.isdigit():
                    j = i + 1
                    while j < len(s) and j < i + 4 and s[j:j + 1].isdigit():
                        j += 1
                    out.append(int(s[i + 1:j], 8) & 0xFF)
                    i = j
                    continue
                out += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(n, n)
                i += 2
                continue
            out.append(c)
            i += 1
        return bytes(out)

    parts = []
    for body in objs.values():
        data = stream(body)
        if b" Tf" not in data:
            continue
        font = None
        for m in re.finditer(rb"/(F[\w+]+)\s+[\d.]+\s+Tf|\(((?:\\.|[^\\()])*)\)|<([0-9A-Fa-f]+)>", data, re.S):
            if m[1]:
                font = cmaps.get(m[1])
                continue
            raw = unescape(m[2]) if m[2] is not None else bytes.fromhex(m[3].decode())
            parts.append(raw.decode("cp1252", "replace") if font is None else "".join(font.get(b, "\ufffd") for b in raw))
    return "".join(parts)


def has_text(pdf: bytes, needle) -> bool:
    squash = lambda t: "".join(str(t).split())
    return squash(needle.decode() if isinstance(needle, bytes) else needle) in squash(pdf_text(pdf))


def readiness(**statuses):
    return {"areas": [{"key": k, "status": statuses.get(k, "ready"), "evidence": REAL, "gap": f"gap-{k}", "next_question": f"question-{k}"} for k in KEYS]}


def extraction():
    return {k: "x" for k, _ in main.config.ANSWER_KEYS}


def report_reply():
    q = lambda point, quote: {"point": point, "quote": quote}
    return {
        "summary": "Listing a taxi driver's homestay online.",
        "experiences": [{"title": "Manali homestay", "what_happened": "A driver had no listing.", "role": "Listed it online",
                         "quote": "I asked him if I could list his homestay online"}],
        "lessons": [q("Helping means seeing what is unseen", "Before I used to think helping meant giving money")],
        "turning_points": [q("Parents advised against it", "my parents said we should not get involved")],
        "traits": [{"trait": "Initiative", "source": "inferred", "quote": "I asked him if I could list his homestay online", "how": "You offered."},
                   {"trait": "Leadership", "source": "inferred", "quote": "I led a team of ten volunteers", "how": "invented"}],
        "themes": [{"title": "Seeing what is unseen", "description": "Hedged.", "strength": "strong"}],
        "recommended": {"theme": "Seeing what is unseen", "why": "It answers the prompt through the homestay."},
        "missing": ["What did Ramesh say?"], "improvements": ["Add the moment you retook the photos."],
        "sections": [{"guidance": f"g{i}", "details": [q("Photos", "His phone photos were too dark"), q("Award", "I won an award")],
                      "to_gather": []} for i in range(5)],
        "recommendations": ["Draft the opening from the photo moment."],
    }


def fake_model(system, user):
    if "readiness assessor" in system:
        return readiness()
    if "Essay Strategy Report" in system:
        return report_reply()
    if "analyse a short college-essay interview" in system:
        return {"summary": "Listed a driver's homestay.", "experiences": [{"point": "Listed homestay", "quote": REAL},
                                                                          {"point": "Won gold", "quote": "I won a gold medal"}],
                "lessons": [], "traits": [], "perspectives": [], "strongest_theme": "Seeing the unseen", "theme_reason": "r"}
    if "extract notes" in system:
        return extraction()
    return {"strongest_story": "Manali.", "story_depth": {"level": "developing", "reason": "r"}, "central_theme": "t"}


class Stopping(unittest.TestCase):
    def test_finish_phrases(self):
        for ok in ("I think that's enough", "Let's finish", "let's wrap up now", "I'm done", "Can we stop here?", "that's all I have"):
            self.assertTrue(interview.wants_to_finish(ok), ok)
        for no in ("The robot arm kept failing", "It was enough of a challenge for the team", "I finished the project on time"):
            self.assertFalse(interview.wants_to_finish(no), no)

    def test_stop_reasons(self):
        half = load(new_session(MANALI))  # 5 answers: the getting-to-know-you half only
        self.assertIsNone(interview.stop_reason(half, ready=True))  # a ready story does not skip the career half
        s = load(new_session(MANALI_FULL))  # 10 answers: both halves, 5 each
        self.assertEqual(interview.stop_reason(s, ready=True), "enough_information")
        self.assertIsNone(interview.stop_reason(s, ready=False))  # still going: nothing says stop
        self.assertEqual(interview.stop_reason(s, now=datetime.utcnow() + timedelta(minutes=14.5)), "time_limit")
        eight = load(new_session({"college": "X", "turns": MANALI_FULL["turns"][:16]}))  # 5 + 3: career half not yet even
        self.assertIsNone(interview.stop_reason(eight, ready=True))
        short = load(new_session({"college": "X", "turns": [["student", "I built a robot."]]}))
        self.assertIsNone(interview.stop_reason(short, ready=True))  # too early to call it enough
        say(short.id, "Let's finish")
        self.assertEqual(interview.stop_reason(load(short.id), ready=False), "student_request")  # the student can always end it
        many = load(new_session({"college": "X", "turns": [["student", f"answer number {i}"] for i in range(interview.MAX_TURNS)]}))
        self.assertEqual(interview.stop_reason(many), "turn_limit")

    def test_chat_stops_on_request_without_asking_the_model(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach a junior chess team."]]})
        say(sid, "I think that's enough")
        with mock.patch.object(ai, "chat_text") as text_model, mock.patch.object(ai, "chat_json") as json_model:
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertTrue(r["complete"])
        self.assertEqual(r["reason"], "student_request")
        self.assertIn("enough information", r["content"])
        text_model.assert_not_called()
        json_model.assert_not_called()
        data = client.get(f"/api/sessions/{sid}").json()
        self.assertEqual(data["interview"]["phase"], "analysis")
        self.assertTrue(data["interview"]["complete"])

    def test_chat_keeps_going_then_hits_the_cap(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach a junior chess team."]]})
        with mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin")), \
                mock.patch.object(ai, "chat_text", return_value="Next question?"):
            self.assertFalse(client.post(f"/api/sessions/{sid}/chat").json()["complete"])
            for i in range(interview.MAX_TURNS):
                say(sid, f"another detail {i}")
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertEqual(r["reason"], "turn_limit")

    def test_coach_prompt_limits_follow_ups_and_keeps_college_for_later(self):
        text = ai.coach_instructions(load(new_session(ROBOTICS)))
        self.assertIn("At most TWO follow-up", text)
        self.assertIn("Do NOT ask why they chose this particular college", text)
        self.assertIn("let's finish", text)
        self.assertIn("8-10 minutes", text)
        self.assertIn("INTERVIEW PROGRESS", text)

    def test_interview_moves_from_getting_to_know_you_to_career(self):
        opening = ai.coach_instructions(load(new_session({"college": "X", "turns": []})))
        self.assertIn("Do NOT open with a deep question about experiences that shaped them", opening)
        self.assertIn("what they are studying", opening)
        early = load(new_session({"college": "X", "turns": [["assistant", "Tell me about yourself?"], ["student", "I'm in Class 12 and I like maths."]]}))
        self.assertEqual(interview.stage(early), "discovery")
        self.assertIn("STAGE 1 of 2: GETTING TO KNOW THE STUDENT", ai.coach_instructions(early))
        five = load(new_session(MANALI))
        self.assertIn("STAGE 2 of 2 STARTS NOW", ai.coach_instructions(five))  # a natural bridge at the halfway point
        later = load(new_session(MANALI_FULL))
        self.assertEqual(interview.stage(later), "career")
        self.assertIn("STAGE 2 of 2: CAREER AND FUTURE", ai.coach_instructions(later))
        self.assertIn("CAREER GUIDANCE", ai.coach_instructions(later))
        self.assertEqual(client.get(f"/api/sessions/{later.id}").json()["interview"]["stage"], "career")

    def test_courses_and_subjects_get_career_guidance(self):
        for said, field in (("I am interested in BCA.", "bca"), ("I really like biology", "biology"), ("I love maths", "maths"),
                            ("I enjoy drawing", "drawing"), ("Mujhe coding pasand hai", "coding"), ("I'm doing B.Com", "b.com")):
            self.assertEqual(prefs.career_mention(said), field, said)
        for story in ("We went on a business trip to Delhi", "A music festival was fun", "My art teacher was strict"):
            self.assertIsNone(prefs.career_mention(story), story)
        sid = new_session({"college": "X", "turns": [["assistant", "What are you studying?"], ["student", "I'm interested in BCA."]]})
        with mock.patch.object(ai, "chat_text", return_value="BCA opens many doors. Which interests you?") as m:
            client.post(f"/api/sessions/{sid}/chat")
        system = m.call_args[0][0]
        self.assertIn('THIS TURN: the student just mentioned "bca"', system)
        self.assertIn("suggest 3 to 6 relevant directions", system)
        self.assertIn("SUGGESTIONS, not conclusions", system)

    def test_describing_current_studies_does_not_trigger_a_career_list_in_stage_1(self):
        for said in ("I'm in Class 12, studying commerce, and I like accounts.", "I study maths and physics."):
            sid = new_session({"college": "X", "turns": [["assistant", "What are you studying?"], ["student", said]]})
            with mock.patch.object(ai, "chat_text", return_value="Nice. What do you enjoy most about it?") as m:
                client.post(f"/api/sessions/{sid}/chat")
            self.assertNotIn("THIS TURN: the student just mentioned", m.call_args[0][0], said)
        sid = new_session({"college": "X", "turns": [["assistant", "What do you enjoy?"], ["student", "I want to study biology."]]})
        with mock.patch.object(ai, "chat_text", return_value="Biology opens many doors. Which interests you?") as m:
            client.post(f"/api/sessions/{sid}/chat")
        self.assertIn('THIS TURN: the student just mentioned "biology"', m.call_args[0][0])  # a clear wish still gets guidance

    def test_suggested_careers_are_never_recorded_as_said_without_the_students_words(self):
        sources = ["I like spotting patterns in the order sheet."]
        raw = {"interest_stated": True, "primary": {"name": "Data Analytics", "quote": "I like spotting patterns in the order sheet"},
               "paths": [{"name": "Cybersecurity", "score": 80, "reason": "Ivy suggested it.", "basis": "said",
                          "evidence": "Cybersecurity: protecting systems and data"},  # a coach line, not the student's words
                         {"name": "Data Analytics", "score": 85, "reason": "You said so.", "basis": "said",
                          "evidence": "I like spotting patterns in the order sheet"}], "confidence": "developing"}
        c = reportlib.build_career(raw, sources)
        cyber = next(p for p in c["paths"] if p["name"] == "Cybersecurity")
        self.assertEqual((cyber["basis"], cyber["evidence"]), ("inferred", ""))
        self.assertEqual(next(p for p in c["paths"] if p["name"] == "Data Analytics")["basis"], "said")

    def test_career_report_separates_suggestions_from_confirmed_interests(self):
        self.assertIn("A suggested option is the student's interest only if the student", reportlib.CAREER_PROMPT)

    def test_college_never_blocks_the_story_interview(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", return_value=readiness(college="missing")):
            self.assertTrue(client.post(f"/api/sessions/{sid}/readiness").json()["ready"])

    def test_mock_interview_also_finishes(self):
        sid = new_session({"college": "X", "turns": [["student", f"answer {i}"] for i in range(6)]})
        with mock.patch.object(main.config, "MOCK_MODE", True):
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertTrue(r["complete"])


class Suggestions(unittest.TestCase):
    def test_options_come_back_clean_and_flag_unsure_answers(self):
        sid = new_session({"college": "X", "turns": [["student", "I visited Manali and spoke with strangers."]]})
        raw = {"lead": "Which fits?", "options": ["Becoming more comfortable with unfamiliar people", {"text": "Curiosity about cultures"},
                                                  "", "x", "Becoming more comfortable with unfamiliar people", "Independence"],
               "detail_tip": "Name one conversation."}
        with mock.patch.object(ai, "chat_json", return_value=raw) as m:
            r = client.post(f"/api/sessions/{sid}/suggest").json()
        self.assertEqual(r["options"], ["Becoming more comfortable with unfamiliar people", "Curiosity about cultures", "Independence"])
        self.assertFalse(r["unsure"])
        self.assertIn("Manali", m.call_args[0][1])  # built from the student's actual answer
        self.assertIn("never add events", m.call_args[0][0])
        say(sid, "I don't know")
        with mock.patch.object(ai, "chat_json", return_value=raw):
            self.assertTrue(client.post(f"/api/sessions/{sid}/suggest").json()["unsure"])

    def test_no_answer_no_suggestions_and_junk_output_is_safe(self):
        sid = new_session({"college": "X", "turns": []})
        with mock.patch.object(ai, "chat_json") as m:
            self.assertEqual(client.post(f"/api/sessions/{sid}/suggest").json()["options"], [])
        m.assert_not_called()
        say(sid, "I run a food drive every winter.")
        with mock.patch.object(ai, "chat_json", return_value={"options": "nope", "lead": 4}):
            self.assertEqual(client.post(f"/api/sessions/{sid}/suggest").json()["options"], [])

    def test_provider_failure_is_a_502_not_a_crash(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", side_effect=RuntimeError("down")):
            self.assertEqual(client.post(f"/api/sessions/{sid}/suggest").status_code, 502)


class Analysis(unittest.TestCase):
    def test_analysis_grounds_facts_and_moves_phase(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", side_effect=fake_model):
            d = client.post(f"/api/sessions/{sid}/analysis").json()
        a = d["analysis"]
        self.assertEqual([x["text"] for x in a["experiences"]], ["Listed homestay"])  # the invented medal is dropped
        self.assertEqual(a["strongest_theme"], "Seeing the unseen")
        self.assertEqual(d["interview"]["phase"], "analysis")
        self.assertEqual(a["clarification"], "")

    def test_one_clarification_at_most_and_only_when_core_is_missing(self):
        sid = new_session(MANALI)

        def model(system, user):
            return readiness(challenge="missing") if "readiness assessor" in system else fake_model(system, user)

        with mock.patch.object(ai, "chat_json", side_effect=model):
            first = client.post(f"/api/sessions/{sid}/analysis").json()["analysis"]
            self.assertEqual(first["clarification"], "question-challenge")
            second = client.post(f"/api/sessions/{sid}/analysis",
                                 json={"clarification_question": "question-challenge", "clarification_answer": "My parents doubted me."}).json()
        self.assertEqual(second["analysis"]["clarification"], "")
        self.assertIn("My parents doubted me.", [m["content"] for m in second["messages"]])

    def test_analysis_needs_an_answer(self):
        sid = new_session({"college": "X", "turns": []})
        self.assertEqual(client.post(f"/api/sessions/{sid}/analysis").status_code, 400)


class ReportFlow(unittest.TestCase):
    def make(self, conv=MANALI, limit=350):
        sid = new_session(conv, limit=limit)
        with mock.patch.object(ai, "chat_json", side_effect=fake_model):
            r = client.post(f"/api/sessions/{sid}/report")
        self.assertEqual(r.status_code, 200, r.text)
        return sid, r.json()

    def test_report_has_every_part_and_exact_word_allocation(self):
        sid, d = self.make()
        r = d["report"]
        self.assertEqual(r["profile"]["student_name"], "Asha Rao")
        self.assertEqual(r["profile"]["prompt"], PROMPT)
        self.assertEqual([x["words"] for x in r["structure"]], [45, 90, 75, 90, 50])
        self.assertEqual([x["title"] for x in r["structure"]], ["Opening", "Life experience", "Character and values", "College connection", "Closing reflection"])
        self.assertEqual(r["total_words"], 350)
        for key in ("summary", "experiences", "lessons", "turning_points", "traits", "themes", "recommended", "missing", "improvements", "recommendations"):
            self.assertTrue(r[key], key)
        self.assertEqual(d["interview"]["phase"], "report")

    def test_unverified_material_is_not_presented_as_the_students(self):
        _, d = self.make()
        r = d["report"]
        self.assertEqual(len(r["traits"]), 1)  # the leadership claim has no quote from the student
        self.assertIn("Ivy\u2019s inference", r["traits"][0])
        self.assertIn("you said", r["lessons"][0])
        self.assertEqual(len(r["structure"][0]["details"]), 1)
        self.assertIn("Confirm before using: Award", r["structure"][0]["to_gather"])

    def test_other_word_limits_total_exactly(self):
        for limit in (250, 500, 650):
            _, d = self.make(limit=limit)
            self.assertEqual(sum(x["words"] for x in d["report"]["structure"]), limit)

    def test_report_survives_refresh_and_edits_persist(self):
        sid, d = self.make()
        got = client.get(f"/api/sessions/{sid}/report").json()  # "refresh": read it back from the database
        self.assertEqual(got["id"], d["report"]["id"])
        self.assertEqual(client.get(f"/api/sessions/{sid}").json()["report"]["id"], got["id"])
        edit = {k: got[k] for k in ("summary", "experiences", "lessons", "turning_points", "traits", "themes", "recommended", "missing",
                                    "improvements", "structure", "recommendations")}
        edit["summary"] = "My own summary of the interview."
        edit["structure"][1]["words"] += 10
        self.assertEqual(client.put(f"/api/sessions/{sid}/report", json=edit).status_code, 422)  # no longer 350
        edit["structure"][2]["words"] -= 10
        ok = client.put(f"/api/sessions/{sid}/report", json=edit)
        self.assertEqual(ok.status_code, 200, ok.text)
        again = client.get(f"/api/sessions/{sid}/report").json()
        self.assertEqual(again["summary"], "My own summary of the interview.")
        self.assertTrue(again["edited"])
        self.assertEqual(sum(x["words"] for x in again["structure"]), 350)

    def test_no_report_yet_and_stale_flag(self):
        sid = new_session(MANALI)
        self.assertEqual(client.get(f"/api/sessions/{sid}/report").status_code, 404)
        self.assertEqual(client.get(f"/api/sessions/{sid}/report.pdf").status_code, 404)
        with mock.patch.object(ai, "chat_json", side_effect=fake_model):
            client.post(f"/api/sessions/{sid}/report")
        self.assertFalse(client.get(f"/api/sessions/{sid}").json()["report_stale"])
        say(sid, "Ramesh got a third booking.")
        self.assertTrue(client.get(f"/api/sessions/{sid}").json()["report_stale"])

    def test_provider_failure_leaves_no_half_report(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", side_effect=RuntimeError("down")):
            self.assertEqual(client.post(f"/api/sessions/{sid}/report").status_code, 502)
        self.assertEqual(client.get(f"/api/sessions/{sid}/report").status_code, 404)

    def test_mock_mode_report(self):
        sid = new_session(MANALI)
        client.patch(f"/api/sessions/{sid}/answers", json={"answers": {"experience": "Helped a taxi driver.", "future": "Economics"}})
        with mock.patch.object(main.config, "MOCK_MODE", True):
            d = client.post(f"/api/sessions/{sid}/report").json()
        self.assertEqual(d["report"]["total_words"], 350)
        self.assertTrue(d["report"]["summary"].startswith("[MOCK]"))


class Intelligence(unittest.TestCase):
    def test_finish_words_inside_a_story_do_not_end_the_interview(self):
        for story in ("When I'm done with school I want to study law",
                      "My coach said that's enough, but I kept practising until the lights went out.",
                      "After practice my dad would say let's finish this drill before dinner",
                      "I am done with feeling shy, so I joined debate", "I was not done."):
            self.assertFalse(interview.wants_to_finish(story), story)
        for wish in ("That was the whole story. I think that\u2019s enough. Thank you!", "No, I\u2019m done.",
                     "I've told you everything, let's finish"):
            self.assertTrue(interview.wants_to_finish(wish), wish)

    def test_tapping_an_idea_steers_ivy_without_becoming_a_student_statement(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What happened?"], ["student", "I visited Manali with friends."],
                                                      ["assistant", "What do you remember most?"]]})
        with mock.patch.object(ai, "chat_text", return_value="Did a stranger ever surprise you there?") as m, \
                mock.patch.object(ai, "chat_json") as check:
            r = client.post(f"/api/sessions/{sid}/chat", json={"focus": "Talking to strangers"}).json()
        self.assertEqual(r["role"], "assistant")
        system, history = m.call_args[0]
        self.assertIn('"Talking to strangers"', system)
        self.assertIn("NOT a fact", system)
        self.assertEqual(history[-1]["role"], "user")  # something for the model to answer
        check.assert_not_called()  # nothing new was said, so nothing to assess
        d = client.get(f"/api/sessions/{sid}").json()
        self.assertEqual([x["content"] for x in d["messages"] if x["role"] == "student"], ["I visited Manali with friends."])

    def test_a_repeated_question_is_asked_again_differently(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What did you do when the arm failed that night?"],
                                                      ["student", "I stayed late."]]})
        with mock.patch.object(ai, "chat_text", side_effect=["What did you do when the arm failed that night?", "Who noticed you stayed?"]):
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertEqual(r["content"], "Who noticed you stayed?")

    def test_word_split_follows_the_story_but_always_totals_the_limit(self):
        default = [45, 90, 75, 90, 50]
        for limit in (50, 250, 350, 999):
            out = reportlib.fit_words([60, 140, 70, 40, 40], limit, main.allocate(limit))
            self.assertEqual(sum(out), limit, out)
            self.assertLessEqual(max(out), round(limit * 0.35))
            self.assertGreaterEqual(min(out), round(limit * 0.10))
        self.assertGreater(reportlib.fit_words([60, 140, 70, 40, 40], 350, default)[1], 90)
        for junk in ([], [0, 0, 0, 0, 0], ["a", 1, 2, 3, 4], [None] * 5, [1, 2, 3]):
            self.assertEqual(reportlib.fit_words(junk, 350, default), default, junk)

    def test_analysis_separates_what_was_said_from_interpretation(self):
        raw = {"values": [{"trait": "Care", "source": "inferred", "quote": REAL}, {"trait": "Courage", "quote": "I fought a bear"}],
               "skills": [{"trait": "list", "source": "said", "quote": REAL}],
               "themes": [{"title": "Seeing the unseen", "why": "The homestay."}],
               "future": {"point": "Could lead towards economics.", "quote": "not something said"}}
        a = reportlib.build_analysis(raw, [REAL + " because he had none"])
        self.assertEqual([(x["text"], x["said"]) for x in a["values"]], [("Care", False)])
        self.assertTrue(a["skills"][0]["said"])
        self.assertFalse(a["future"]["said"])
        self.assertEqual(a["themes"][0]["title"], "Seeing the unseen")


class ReportEdits(unittest.TestCase):
    def test_new_fields_are_editable_and_omitted_fields_are_kept(self):
        sid = new_session(MANALI)

        def model(system, user):
            reply = fake_model(system, user)
            if "Essay Strategy Report" in system:
                for g, w in zip(reply["sections"], [50, 120, 70, 60, 50]):
                    g["words"] = w
                reply["direction"] = {"opening": "Open on the photos."}
                reply["recommended"]["message"] = "Notice what is there."
            return reply

        with mock.patch.object(ai, "chat_json", side_effect=model):
            r = client.post(f"/api/sessions/{sid}/report").json()["report"]
        self.assertEqual([x["words"] for x in r["structure"]], [50, 120, 70, 60, 50])
        structure = r["structure"]
        structure[0]["title"] = "The dark photos"
        ok = client.put(f"/api/sessions/{sid}/report", json={"structure": structure, "direction": {"closing": "My question now."}})
        self.assertEqual(ok.status_code, 200, ok.text)
        got = client.get(f"/api/sessions/{sid}/report").json()
        self.assertEqual(got["structure"][0]["title"], "The dark photos")
        self.assertEqual(got["direction"]["opening"], "Open on the photos.")
        self.assertEqual(got["direction"]["closing"], "My question now.")
        self.assertEqual(got["recommended"]["message"], "Notice what is there.")
        self.assertEqual(got["summary"], r["summary"])
        four = client.put(f"/api/sessions/{sid}/report", json={"structure": structure[:4]})
        self.assertEqual(four.status_code, 422)  # always five sections
        pdf = client.get(f"/api/sessions/{sid}/report.pdf").content
        for needle in (b"The dark photos", b"My question now.", b"Total word count", b"Essay direction"):
            self.assertTrue(has_text(pdf, needle), needle)

    def test_pdf_renders_with_every_field_at_its_maximum(self):
        long = lambda n: ("unbroken" * 40 + " " + "word " * 2000)[:n]
        report = {"profile": {"student_name": long(120), "college": long(200), "prompt": long(1500), "word_limit": 350},
                  "generated_at": "", "summary": long(3000),
                  **{k: [long(2000)] * 12 for k in ("experiences", "lessons", "turning_points", "traits", "values", "skills",
                                                    "perspectives", "missing", "improvements", "recommendations")},
                  "themes": [{"title": long(200), "description": long(1500), "strength": "strong"}] * 8,
                  "recommended": {"theme": long(500), "why": long(2000), "story": long(2000), "message": long(1000)},
                  "direction": {k: long(2000) for k in reportlib.DIRECTION_KEYS},
                  "structure": [{"title": long(120), "words": 70, "guidance": long(3000), "details": [long(2000)] * 12,
                                 "to_gather": [long(2000)] * 12} for _ in range(5)]}
        self.assertTrue(report_pdf.render(report).startswith(b"%PDF"))


class Pdf(unittest.TestCase):
    def test_pdf_is_the_stored_report_not_a_screenshot(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", side_effect=fake_model):
            client.post(f"/api/sessions/{sid}/report")
        got = client.get(f"/api/sessions/{sid}/report").json()
        edit = {k: got[k] for k in ("summary", "experiences", "lessons", "turning_points", "traits", "themes", "recommended", "missing",
                                    "improvements", "structure", "recommendations")}
        edit["summary"] = "Edited summary text for the PDF."
        client.put(f"/api/sessions/{sid}/report", json=edit)
        r = client.get(f"/api/sessions/{sid}/report.pdf")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "application/pdf")
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertIn("Asha-Rao", r.headers["content-disposition"])
        pdf = r.content
        self.assertTrue(pdf.startswith(b"%PDF"))
        # Text, not a picture of the page: the only images are the small ReachIvy logo and emblem.
        import re
        widths = [int(w) for w in re.findall(rb"/Subtype /Image /Type /XObject /Width (\d+)", pdf)]
        self.assertLessEqual(len(widths), 6)
        self.assertTrue(all(w <= 400 for w in widths), widths)
        for needle in (b"Essay Strategy Report", b"Asha Rao", b"Ashoka University", b"Edited summary text for the PDF.", b"Opening",
                       b"Closing reflection", b"Word allocation", b"Page 1 of", PROMPT.encode()[:40]):
            self.assertTrue(has_text(pdf, needle), needle)

    def test_layout_handles_long_content_and_odd_characters(self):
        report = {"profile": {"student_name": "Zo\u00eb \u0928\u092e\u0938\u094d\u0924\u0947", "college": "A & B <College>", "prompt": "Why? " * 80, "word_limit": 350},
                  "generated_at": "2026-12-22T10:00:00+00:00", "summary": "word " * 900,
                  "experiences": ["Long item " * 60] * 12, "lessons": [], "turning_points": [], "traits": [],
                  "themes": [{"title": "T", "description": "d " * 300, "strength": "strong"}] * 3,
                  "recommended": {"theme": "x", "why": "y"}, "missing": [], "improvements": [],
                  "structure": [{"title": f"S{i}", "words": w, "guidance": "g " * 400, "details": ["d"] * 6, "to_gather": ["t"] * 6}
                                for i, w in enumerate([45, 90, 75, 90, 50])],
                  "recommendations": ["r"]}
        pdf = report_pdf.render(report)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreaterEqual(pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page "), 3)  # several pages, none lost
        self.assertTrue(has_text(pdf, "Page 3 of"))


class VoiceFinish(unittest.TestCase):
    def test_relay_signals_complete_after_the_student_asks_to_finish(self):
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))
        sent = []

        class Upstream:
            async def send(self, raw):
                e = json.loads(raw)
                sent.append(e)
                if e["type"] == "response.create":
                    await queue.put(json.dumps({"type": "response.created"}))
                    await queue.put(json.dumps({"type": "response.done", "response": {"status": "completed"}}))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await queue.get()

        async def connect():
            return Upstream()

        sid = new_session({"college": "X", "turns": [["student", "I coach a junior chess team."]]})
        got = []
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin")):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "ready":
                    pass
                ws.send_text(json.dumps({"type": "text", "text": "Let's finish, that's enough"}))
                for _ in range(60):
                    m = ws.receive_json()
                    got.append(m["type"])
                    if m["type"] == "complete":
                        self.assertEqual(m["reason"], "student_request")
                        break
                ws.send_text(json.dumps({"type": "end"}))
        self.assertIn("complete", got)
        self.assertEqual(load(sid).answers["_phase"], "analysis")

    def test_app_decided_stop_sends_a_goodbye_with_no_question(self):
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))
        sent = []

        class Upstream:
            async def send(self, raw):
                e = json.loads(raw)
                sent.append(e)
                if e["type"] == "response.create":
                    await queue.put(json.dumps({"type": "response.created"}))
                    await queue.put(json.dumps({"type": "response.done", "response": {"status": "completed"}}))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await queue.get()

        async def connect():
            return Upstream()

        sid = new_session(MANALI_FULL)  # enough evidence once the check runs, and both halves covered
        done = False
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(ai, "chat_json", return_value=readiness()):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                for _ in range(80):
                    m = ws.receive_json()
                    if m["type"] == "complete":
                        done = m["reason"] == "enough_information"
                        break
                ws.send_text(json.dumps({"type": "end"}))
        self.assertTrue(done)
        goodbyes = [e for e in sent if e["type"] == "response.create" and "response" in e]
        self.assertEqual(len(goodbyes), 1)
        self.assertIn("Do NOT ask any question", goodbyes[0]["response"]["instructions"])


    def test_idea_chip_and_resume(self):
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))
        sent = []

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))
                if sent[-1]["type"] == "response.create":
                    await queue.put(json.dumps({"type": "response.done", "response": {"status": "completed"}}))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await queue.get()

        async def connect():
            return Upstream()

        sid = new_session({"college": "X", "turns": [["student", "I coach chess."], ["assistant", "What was hard about it?"]]})
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin")):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "ready":
                    pass
                ws.send_text(json.dumps({"type": "focus", "text": "A match that went wrong"}))
                while ws.receive_json().get("type") != "response_done":
                    pass
                ws.send_text(json.dumps({"type": "end"}))
        asked = [e for e in sent if e["type"] == "response.create"]
        self.assertEqual(len(asked), 1)  # no unprompted question on top of the one still waiting
        self.assertIn("A match that went wrong", asked[0]["response"]["instructions"])
        self.assertEqual(interview.turns(load(sid)), 1)  # the chip is not something the student said


class _RelayCall:
    """Runs one relay call against a scripted fake provider (shared by the voice turn tests)."""

    LOUD = (b"\xb8\x0b" * 960)  # one 40 ms frame at amplitude 3000

    def _call(self, script):
        """script: list of ('mic', seconds) | ('up', event_type) | ('client', json) | ('sleep', s). Returns (sent, stt_lengths, msgs)."""
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))
        sent, stt, loop = [], [], {}

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                loop["l"] = asyncio.get_running_loop()
                return await queue.get()

        def push(event):  # from the test thread into the relay's event loop, thread-safely
            loop["l"].call_soon_threadsafe(queue.put_nowait, json.dumps(event if isinstance(event, dict) else {"type": event}))

        async def connect():
            return Upstream()

        def fake_stt(pcm, lang=None):
            stt.append(len(pcm) / 48000)
            return self.stt_text(len(stt)) if hasattr(self, "stt_text") else f"answer {len(stt)}"

        sid = new_session({"college": "X", "turns": [["student", "I coach chess."], ["assistant", "What was hard about it?"]]})
        main._voice_starts.clear()
        for k in [k for k in main._hits if k.startswith("voice:")]:
            main._hits[k].clear()  # many relay tests run in one hour from one address: keep the hourly voice limit out of the way
        msgs = []
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(voice, "_stt", fake_stt), \
                mock.patch.object(voice, "TURN_GRACE_S", 0.4), mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin")):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "ready":
                    pass
                for kind, arg in script:
                    if kind == "mic":
                        for _ in range(int(arg / 0.04)):
                            ws.send_bytes(self.LOUD)
                        time.sleep(0.1)
                    elif kind == "up":
                        push(arg)
                        time.sleep(0.1)
                    elif kind == "client":
                        ws.send_text(json.dumps(arg))
                        time.sleep(0.1)
                    else:
                        time.sleep(arg)
                ws.send_text(json.dumps({"type": "end"}))
                while True:
                    raw = ws.receive()
                    if raw.get("bytes") is not None:
                        continue  # Ivy's audio forwarded to the browser
                    m = json.loads(raw["text"])
                    msgs.append(m)
                    if m["type"] == "closed":
                        break
        return sent, stt, msgs, sid


class VoiceTurns(_RelayCall, unittest.TestCase):
    """Spoken turns: the end of a turn is detected by the provider; a pause inside an answer must not split it."""

    def test_provider_does_not_auto_reply_the_relay_does(self):
        sent, *_ = self._call([])
        td = sent[0]["session"]["audio"]["input"]["turn_detection"]
        self.assertEqual(td["type"], "semantic_vad")
        self.assertIs(td["create_response"], False)

    def test_a_finished_answer_is_transcribed_once_and_ivy_replies_automatically(self):
        sent, stt, msgs, sid = self._call([("mic", 0.4), ("up", "input_audio_buffer.speech_started"), ("mic", 1.2),
                                           ("up", "input_audio_buffer.speech_stopped"), ("up", "input_audio_buffer.committed"), ("sleep", 0.8)])
        self.assertEqual(len(stt), 1)
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 1)  # reply requested with no button press
        self.assertIn("answer 1", [m.get("text") for m in msgs if m["type"] == "student_final"])

    def test_a_pause_inside_an_answer_does_not_split_it(self):
        sent, stt, msgs, sid = self._call([
            ("up", "input_audio_buffer.speech_started"), ("mic", 0.8), ("up", "input_audio_buffer.committed"),   # "Hi, I'm Ivy." [pause]
            ("up", "input_audio_buffer.speech_started"), ("mic", 1.6), ("up", "input_audio_buffer.committed"),   # carries on within the grace
            ("sleep", 0.8)])
        self.assertEqual(len(stt), 1)  # one answer, one transcription
        self.assertGreater(stt[0], 2.0)  # with both parts in it
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 1)  # no reply started and cancelled
        students = [m for m in load_msgs(sid) if m.role == "student"]
        self.assertEqual([m.content for m in students][-1], "answer 1")
        self.assertEqual(len(students), 2)  # the earlier typed answer + this one spoken answer

    def test_separate_answers_after_the_grace_stay_separate(self):
        sent, stt, *_ = self._call([
            ("up", "input_audio_buffer.speech_started"), ("mic", 0.8), ("up", "input_audio_buffer.committed"), ("sleep", 0.8),
            ("up", "input_audio_buffer.speech_started"), ("mic", 0.8), ("up", "input_audio_buffer.committed"), ("sleep", 0.8)])
        self.assertEqual(len(stt), 2)
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 2)

    def test_im_done_speaking_replies_at_once_and_only_once(self):
        sent, stt, *_ = self._call([("up", "input_audio_buffer.speech_started"), ("mic", 1.0), ("client", {"type": "commit"}),
                                    ("up", "input_audio_buffer.committed"), ("sleep", 0.15)])
        self.assertEqual(len(stt), 1)
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 1)

    def test_typing_during_the_grace_keeps_order_and_asks_for_one_reply(self):
        sent, stt, msgs, sid = self._call([("up", "input_audio_buffer.speech_started"), ("mic", 1.0), ("up", "input_audio_buffer.committed"),
                                           ("client", {"type": "text", "text": "And then I wrote it down."}), ("sleep", 0.8)])
        self.assertEqual(len(stt), 1)
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 1)
        students = [m.content for m in load_msgs(sid) if m.role == "student"]
        self.assertEqual(students[-2:], ["answer 1", "And then I wrote it down."])  # spoken part first, then the typed one


class VoiceReliability(_RelayCall, unittest.TestCase):
    """Failures that used to leave the student waiting in silence now recover or say what happened."""

    TURN = [("up", "input_audio_buffer.speech_started"), ("mic", 1.0), ("up", "input_audio_buffer.committed"), ("sleep", 0.7)]
    FAILED = {"type": "response.done", "response": {"status": "failed", "status_details": {"error": {"code": "server_error"}}}}

    def test_a_failed_reply_is_retried_once_then_the_student_is_told(self):
        sent, stt, msgs, _ = self._call(self.TURN + [("up", "response.created"), ("up", self.FAILED), ("sleep", 0.3),
                                                     ("up", "response.created"), ("up", self.FAILED), ("sleep", 0.3)])
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 2)  # the turn's request + one retry
        notices = [m["message"] for m in msgs if m["type"] == "notice"]
        self.assertTrue(any("couldn't answer just then" in n for n in notices), notices)
        self.assertTrue(any(m["type"] == "response_done" and m.get("audio") is False for m in msgs))

    AUDIO = {"type": "response.output_audio.delta", "delta": base64.b64encode(b"\x00\x01" * 24000 * 5).decode()}  # 5 s of Ivy

    def test_ivy_hearing_her_own_voice_is_not_saved_as_the_students_answer(self):
        self.stt_text = lambda n: "What exactly did you do to get his homestay listed online"
        coach = [("up", "response.created"), ("up", self.AUDIO),
                 ("up", {"type": "response.output_audio_transcript.done", "transcript": "That's generous. What exactly did you do to get his homestay listed online?"}),
                 ("up", {"type": "response.done", "response": {"status": "completed"}})]
        sent, stt, msgs, sid = self._call(coach + self.TURN + [("sleep", 0.5)])
        self.assertEqual(len(stt), 1)
        self.assertIn("student_drop", [m["type"] for m in msgs])
        self.assertTrue(any("own voice" in m.get("message", "") for m in msgs if m["type"] == "notice"))
        self.assertEqual([m.content for m in load_msgs(sid) if m.role == "student"], ["I coach chess."])  # nothing new saved

    def test_a_genuine_answer_that_echoes_ivys_words_is_kept(self):
        self.stt_text = lambda n: "I did get his homestay listed online"  # mirrors her question, but it is an answer
        coach = [("up", "response.created"), ("up", self.AUDIO),
                 ("up", {"type": "response.output_audio_transcript.done", "transcript": "What exactly did you do to get his homestay listed online?"}),
                 ("up", {"type": "response.done", "response": {"status": "completed"}})]
        sent, stt, msgs, sid = self._call(coach + self.TURN + [("sleep", 0.5)])
        self.assertNotIn("student_drop", [m["type"] for m in msgs])
        self.assertEqual([m.content for m in load_msgs(sid) if m.role == "student"][-1], "I did get his homestay listed online")

    def test_repeating_ivys_words_after_she_finished_speaking_is_kept(self):
        self.stt_text = lambda n: "What exactly did you do to get his homestay listed online"
        coach = [("up", "response.created"),  # no audio playing: the student is quoting her, not an echo
                 ("up", {"type": "response.output_audio_transcript.done", "transcript": "What exactly did you do to get his homestay listed online?"}),
                 ("up", {"type": "response.done", "response": {"status": "completed"}})]
        sent, stt, msgs, sid = self._call(coach + self.TURN + [("sleep", 0.5)])
        self.assertNotIn("student_drop", [m["type"] for m in msgs])

    def test_each_failure_gets_its_own_retry_after_a_good_reply(self):
        OK = {"type": "response.done", "response": {"status": "completed"}}
        sent, *_ = self._call(self.TURN + [("up", "response.created"), ("up", self.FAILED), ("sleep", 0.3),   # retry 1
                                           ("up", "response.created"), ("up", OK), ("sleep", 0.2),
                                           ("client", {"type": "text", "text": "And then I wrote it down."}),
                                           ("up", "response.created"), ("up", self.FAILED), ("sleep", 0.3)])  # retry 2
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 4)  # turn, retry, typed turn, retry

    def test_a_failed_transcription_is_explained_not_silently_dropped(self):
        self.stt_text = lambda n: ""
        sent, stt, msgs, _ = self._call(self.TURN + [("sleep", 0.3)])
        self.assertIn("student_drop", [m["type"] for m in msgs])
        self.assertTrue(any("couldn't write that answer down" in m.get("message", "") for m in msgs if m["type"] == "notice"))
        self.assertEqual(len([e for e in sent if e["type"] == "response.create"]), 1)  # Ivy still replies: she heard the audio


def load_msgs(sid):
    with SessionLocal() as db:
        return list(db.get(BSession, sid).messages)


class Speed(unittest.TestCase):
    def test_reply_does_not_wait_for_a_slow_readiness_check(self):
        sid = new_session(MANALI)  # 5 answers, so the check runs on this turn

        def slow_check(system, user):
            time.sleep(4)
            return readiness(challenge="thin")

        with mock.patch.object(ai, "chat_json", side_effect=slow_check), mock.patch.object(ai, "chat_text", return_value="What did Ramesh say?"):
            t = time.time()
            r = client.post(f"/api/sessions/{sid}/chat").json()
            took = time.time() - t
            self.assertEqual(r["content"], "What did Ramesh say?")
            self.assertLess(took, 3.0)  # reply + short grace, not reply + the whole check
            deadline = time.time() + 10
            while not load(sid).answers.get("_readiness") and time.time() < deadline:
                time.sleep(0.1)  # the check carries on in the background and saves its verdict
        self.assertFalse(load(sid).answers["_readiness"]["ready"])

    def test_ready_verdict_from_the_background_closes_the_next_turn(self):
        sid = new_session(MANALI_FULL)
        with mock.patch.object(ai, "chat_json", return_value=readiness()), mock.patch.object(ai, "chat_text", return_value="Drafted question?"):
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertTrue(r["complete"])  # the check finished within the grace period: closes now
        self.assertEqual(r["content"], interview.closing_message("enough_information"))


class Cors(unittest.TestCase):
    def test_local_dev_origins_on_any_port_are_allowed_and_others_are_not(self):
        def allowed(origin):
            r = client.options("/api/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
            return r.headers.get("access-control-allow-origin") == origin
        for ok in ("http://localhost:3000", "http://localhost:3001", "http://127.0.0.1:3000", "http://[::1]:3000", "http://192.168.1.100:3000"):
            self.assertTrue(allowed(ok), ok)
        for no in ("https://evil.example.com", "http://localhost.evil.com", "http://192.168.1.100.evil.com"):
            self.assertFalse(allowed(no), no)


class UnicodePdf(unittest.TestCase):
    def test_devanagari_name_renders_with_an_embedded_font(self):
        from app import pdf_fonts
        if not pdf_fonts.fonts().unicode or not pdf_fonts.fonts().fallback_for("आरव"):
            self.skipTest("no Unicode / Devanagari font on this machine")
        markup = pdf_fonts.markup("आरव शर्मा (Aarav)")
        self.assertIn("<font name=", markup)
        self.assertIn("(Aarav)", markup)  # Latin stays in the base font
        report = {"profile": {"student_name": "आरव शर्मा", "college": "दिल्ली विश्वविद्यालय", "prompt": PROMPT, "word_limit": 350},
                  "summary": "मनाली में रमेश से मुलाक़ात — a mixed-script summary.", "structure": [],
                  "traits": ["पहल [Ivy\u2019s inference]: आपने मदद की। Evidence: \u201cमैंने पूछा\u201d"]}
        pdf = report_pdf.render(report)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertNotIn(b"/BaseFont /Helvetica-Bold", pdf)  # body fonts are embedded TrueType, not the built-in set
        if pdf_fonts.SHAPING:
            self.assertTrue(pdf_fonts.fonts().fallbacks)

    def test_unicode_filename(self):
        cd = report_pdf.disposition({"profile": {"student_name": "आरव शर्मा"}})
        self.assertIn('filename="ReachIvy-Essay-Strategy-student.pdf"', cd)  # ASCII fallback for old clients
        self.assertIn("filename*=UTF-8''ReachIvy-Essay-Strategy-%E0%A4%86", cd)
        self.assertIn("%E0%A5%8D", cd)  # the virama is kept, not split out of the name
        self.assertNotIn("filename*", report_pdf.disposition({"profile": {"student_name": "Asha Rao"}}))


class Concise(unittest.TestCase):
    def test_tidy_report_removes_repetition_but_keeps_points(self):
        q = "\u201cBefore I used to think helping meant giving money\u201d"
        r = {
            "traits": ["Initiative [Ivy\u2019s inference]: You offered. Evidence: \u201cI asked him if I could list his homestay online\u201d"],
            "values": [], "skills": [],
            "perspectives": [f"Help means noticing. (you said: {q})"],
            "experiences": [], "lessons": [f"Your idea of helping changed. (you said: {q})", f"Your idea of helping changed. (you said: {q})"],
            "turning_points": ["The interview does not identify a single separate moment when that change occurred."],
            "missing": ["Which online platform you used for Ramesh's homestay."],
            "improvements": ["Name the online platform you used for the homestay listing.", "Add the moment you retook the photos."],
            "recommendations": ["Keep the essay on Manali."],
            "structure": [{"title": "Opening", "words": 70, "guidance": "g",
                           "details": ["You offered first. (you said: \u201cI asked him if I could list his homestay online\u201d)"],
                           "to_gather": ["Which platform you used for the homestay, if you remember.", "What Ramesh said."]}],
        }
        out = reportlib.tidy_report(r)
        self.assertEqual(out["turning_points"], [])  # filler is dropped
        self.assertEqual(len(out["lessons"]), 1)  # duplicate dropped
        self.assertIn("you said", out["perspectives"][0])  # first use keeps its quote
        self.assertNotIn("you said", out["lessons"][0])  # the repeat loses only the quote...
        self.assertIn("Your idea of helping changed.", out["lessons"][0])  # ...never the point
        self.assertEqual(out["structure"][0]["details"], ["You offered first."])  # already shown as trait evidence
        self.assertEqual(out["improvements"], ["Add the moment you retook the photos."])  # repeated 'missing'
        self.assertEqual(out["structure"][0]["to_gather"], ["What Ramesh said."])
        self.assertIn("Evidence:", out["traits"][0])  # evidence for an inference is never removed

    def test_pdf_prints_each_quote_once_without_changing_the_saved_report(self):
        q = "(you said: \u201cHe got two bookings before we left\u201d)"
        report = {"profile": {"student_name": "Asha Rao", "college": "Ashoka", "prompt": PROMPT, "word_limit": 350},
                  "lessons": [f"Bookings mattered. {q}"], "structure": [{"title": "A", "words": 350, "guidance": "g", "details": [f"Two bookings. {q}"], "to_gather": []}]}
        pdf = report_pdf.render(report)
        self.assertEqual(pdf_text(pdf).count("He got two bookings before we left"), 1)
        self.assertIn(q, report["structure"][0]["details"][0])  # the stored (edited) report is untouched


from app import prefs  # noqa: E402


def career_reply():
    return {"interest_stated": True, "primary": {"name": "Data Science", "quote": "I want to study data science"},
            "paths": [{"name": "Machine Learning", "score": 140, "reason": "r1", "evidence": "I built a model for fun", "basis": "said"},
                      {"name": "Data Science", "score": 88.6, "reason": "r2", "evidence": "I want to study data science", "basis": "said"},
                      {"name": "Data Analytics", "score": "x", "reason": "bad score is dropped"}],
            "strengths": [{"point": "Curiosity", "quote": "I want to study data science"}], "develop": ["Python"], "recommended": "Explore DS.",
            "alternatives": ["Business Intelligence"], "next_steps": ["Take a statistics course"], "projects": ["Analyse a public dataset"],
            "to_explore": ["What problems do you want to solve?"], "confidence": "well_supported"}


class Preferences(unittest.TestCase):
    def test_language_and_voice_are_saved_changed_and_resumed(self):
        r = client.post("/api/sessions", json={"student_name": "A", "college": "X", "prompt": PROMPT, "language": "hinglish", "voice": "cedar"}).json()
        self.assertEqual(r["preferences"], {"language": "hinglish", "voice": "cedar"})
        p = client.patch(f"/api/sessions/{r['id']}/preferences", json={"language": "hi"}).json()
        self.assertEqual(p["preferences"], {"language": "hi", "voice": "cedar"})  # voice untouched
        self.assertEqual(client.get(f"/api/sessions/{r['id']}").json()["preferences"]["language"], "hi")  # resume keeps it
        self.assertEqual(client.patch(f"/api/sessions/{r['id']}/preferences", json={"voice": "robot-9"}).status_code, 422)
        self.assertEqual(client.post("/api/sessions", json={"college": "X", "prompt": PROMPT, "language": "klingon"}).status_code, 422)
        old = client.post("/api/sessions", json={"college": "X", "prompt": PROMPT}).json()
        self.assertEqual(old["preferences"], {"language": "en", "voice": "marin"})  # existing sessions default to English + Marin

    def test_options_only_offer_verified_voices_and_honest_language_support(self):
        o = client.get("/api/preferences/options").json()
        self.assertEqual({v["id"] for v in o["voices"]}, {"alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"})
        support = {l["code"]: l["voice"] for l in o["languages"]}
        self.assertEqual(support["en"], "full")
        self.assertEqual(support["hi"], "full")
        self.assertEqual(support["ta"], "text")  # speech recognition failed live: typing only, said so in the UI
        self.assertTrue(all(l["note"] for l in o["languages"] if l["voice"] != "full"))

    def test_language_reaches_coach_analysis_and_report(self):
        sid = new_session(MANALI)
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": "hinglish"})
        text = ai.coach_instructions(load(sid))
        self.assertIn("LANGUAGE: The student chose Hinglish", text)
        self.assertIn("Latin (Roman) letters", text)
        self.assertIn("CAREER GUIDANCE", text)
        self.assertNotIn("LANGUAGE:", ai.coach_instructions(load(new_session(MANALI))))  # English is unchanged
        seen = []

        def spy(system, user):
            seen.append(system)
            return fake_model(system, user)

        with mock.patch.object(ai, "chat_json", side_effect=spy):
            client.post(f"/api/sessions/{sid}/analysis")
            client.post(f"/api/sessions/{sid}/report")
        for marker in ("analyse a short college-essay interview", "Essay Strategy Report", "career counsellor reviewing"):
            prompt = next(x for x in seen if marker in x)
            self.assertIn("Write every string value in Hinglish", prompt, marker)
        self.assertEqual(client.get(f"/api/sessions/{sid}/report").json()["language"], "hinglish")


class CareerDiscovery(unittest.TestCase):
    def test_mentions(self):
        self.assertEqual(prefs.career_mention("I am interested in Data Science."), "data science")
        self.assertEqual(prefs.career_mention("Mujhe Data Science mein interest hai"), "data science")
        self.assertEqual(prefs.career_mention("I want to become a doctor"), "doctor")
        self.assertEqual(prefs.career_mention("I want to work in AI"), "artificial intelligence")
        self.assertIsNone(prefs.career_mention("We went to a music festival in Goa"))
        self.assertIsNone(prefs.career_mention("My dad was on a business trip"))

    def test_ivy_explains_a_named_field_once(self):
        sid = new_session({"college": "X", "turns": [["student", "I am interested in Data Science."]]})
        with mock.patch.object(ai, "chat_text", return_value="Data Science is... What do you enjoy?") as m:
            client.post(f"/api/sessions/{sid}/chat")
        self.assertIn('just mentioned "data science"', m.call_args[0][0])
        say(sid, "I like data science because of numbers.")
        with mock.patch.object(ai, "chat_text", return_value="What sparked it?") as m:
            client.post(f"/api/sessions/{sid}/chat")
        self.assertNotIn("THIS TURN: the student just named", m.call_args[0][0])  # explained once only

    def test_hindi_and_hinglish_finishing(self):
        for ok in ("bas, khatam karte hain", "Theek hai, bas itna hi", "ठीक है, बस इतना ही।", "ho gaya"):
            self.assertTrue(interview.wants_to_finish(ok), ok)
        for no in ("phir sab theek ho gaya aur hum ghar gaye", "Bas stop par humne Ramesh ko dekha"):
            self.assertFalse(interview.wants_to_finish(no), no)
        self.assertIn("analysis", interview.closing_message("student_request", "hinglish"))

    def test_career_analysis_is_grounded_and_honest(self):
        sources = ["I want to study data science because I like finding patterns."]
        c = reportlib.build_career(career_reply(), sources)
        self.assertEqual([p["name"] for p in c["paths"]], ["Machine Learning", "Data Science"])  # sorted, bad score dropped
        self.assertEqual(c["paths"][0]["score"], 100)  # clamped
        self.assertEqual(c["paths"][0]["basis"], "inferred")  # its quote was never said
        self.assertEqual(c["paths"][0]["evidence"], "")
        self.assertEqual(c["paths"][1]["score"], 89)
        self.assertTrue(c["primary"]["said"])
        self.assertEqual(c["status"], "well_supported")
        self.assertIn("not a validated aptitude test", c["note"])
        thin = reportlib.build_career(career_reply(), ["I like art."])
        self.assertEqual(thin["status"], "preliminary")  # no real evidence: never shown as well supported
        none = reportlib.build_career({"interest_stated": False, "paths": [], "to_explore": ["What do you enjoy?"]}, sources)
        self.assertEqual(none["status"], "insufficient")

    def test_report_pdf_and_edits_include_the_career_analysis(self):
        sid = new_session({"college": "X", "turns": [["student", "I want to study data science because I like finding patterns."]]})

        def model(system, user):
            return career_reply() if "career counsellor reviewing" in system else fake_model(system, user)

        with mock.patch.object(ai, "chat_json", side_effect=model):
            client.post(f"/api/sessions/{sid}/report")
        r = client.get(f"/api/sessions/{sid}/report").json()
        self.assertEqual(r["career"]["primary"]["name"], "Data Science")
        edit = {k: r[k] for k in ("summary", "structure")}
        self.assertEqual(client.put(f"/api/sessions/{sid}/report", json=edit).status_code, 200)
        self.assertEqual(client.get(f"/api/sessions/{sid}/report").json()["career"]["primary"]["name"], "Data Science")  # kept
        car = {**r["career"], "next_steps": ["Join the coding club"]}
        self.assertEqual(client.put(f"/api/sessions/{sid}/report", json={**edit, "career": car}).status_code, 200)
        pdf = client.get(f"/api/sessions/{sid}/report.pdf").content
        for needle in ("Career Interest & Suitability Analysis", "Machine Learning", "100%", "Join the coding club", "not a validated aptitude test"):
            self.assertTrue(has_text(pdf, needle), needle)


class HinglishEverywhere(unittest.TestCase):
    """The chosen language leads Ivy's instructions (the voice model weighs the start most) and reaches the spoken goodbye."""

    def test_language_rule_comes_first_and_the_opening_has_a_hinglish_example(self):
        sid = client.post("/api/sessions", json={"student_name": "A", "college": "X", "prompt": PROMPT, "language": "hinglish"}).json()["id"]
        text = ai.coach_instructions(load(sid))
        self.assertTrue(text.startswith("LANGUAGE (most important rule): the student chose Hinglish"))
        self.assertIn("Main Ivy hoon", text)  # the opening example
        self.assertIn("LANGUAGE: The student chose Hinglish", text)  # and still the detailed rule at the end
        later = ai.coach_instructions(load(sid), started=True)
        self.assertTrue(later.startswith("LANGUAGE (most important rule)"))
        self.assertNotIn("Main Ivy hoon", later)  # the example is for the opening only
        english = ai.coach_instructions(load(new_session({"college": "X", "turns": []})))
        self.assertTrue(english.startswith("You are Ivy"))  # English unchanged
        self.assertNotIn("LANGUAGE", english)

    def test_hindi_head_rule_and_text_only_languages_keep_their_rule(self):
        for code, name in (("hi", "Hindi"), ("mr", "Marathi"), ("te", "Telugu"), ("ta", "Tamil"), ("gu", "Gujarati"), ("bn", "Bengali")):
            sid = client.post("/api/sessions", json={"student_name": "A", "college": "X", "prompt": PROMPT, "language": code}).json()["id"]
            self.assertTrue(ai.coach_instructions(load(sid)).startswith(f"LANGUAGE (most important rule): the student chose {name}"), code)

    def test_the_spoken_goodbye_is_in_the_chosen_language(self):
        self.assertIn("LANGUAGE: The student chose Hinglish", interview.closing_instructions("enough_information", "hinglish"))
        self.assertNotIn("LANGUAGE", interview.closing_instructions("enough_information", "en"))

    def _goodbye(self, start_lang, switch_to=None):
        """Runs a call on a 10-answer session; readiness turns 'ready' after one typed answer. Returns the goodbye's instructions."""
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))
        sent, verdict = [], {"v": readiness(challenge="thin")}

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await queue.get()

        async def connect():
            return Upstream()

        sid = new_session(MANALI_FULL)
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": start_lang})
        main._voice_starts.clear()
        for k in [k for k in main._hits if k.startswith("voice:")]:
            main._hits[k].clear()
        bye = lambda: [e for e in sent if e["type"] == "response.create" and "Do NOT ask any question" in str(e.get("response"))]
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(ai, "chat_json", side_effect=lambda *a: verdict["v"]):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "ready":
                    pass
                time.sleep(0.5)  # the connect-time readiness check: not ready, so no goodbye yet
                self.assertFalse(bye())
                if switch_to:
                    client.patch(f"/api/sessions/{sid}/preferences", json={"language": switch_to})
                    ws.send_text(json.dumps({"type": "prefs"}))
                    while ws.receive_json().get("type") != "prefs_applied":
                        pass
                verdict["v"] = readiness()
                ws.send_text(json.dumps({"type": "text", "text": "I also volunteer at a local library on weekends."}))
                for _ in range(50):
                    if bye():
                        break
                    time.sleep(0.1)
                ws.send_text(json.dumps({"type": "end"}))
        self.assertTrue(bye())
        return bye()[0]["response"]["instructions"]

    def test_relay_goodbye_is_in_hinglish_for_a_hinglish_call(self):
        self.assertIn("The student chose Hinglish", self._goodbye("hinglish"))

    def test_relay_goodbye_follows_a_mid_call_switch_to_hinglish(self):
        self.assertIn("The student chose Hinglish", self._goodbye("en", switch_to="hinglish"))

    def test_relay_goodbye_stays_english_for_english(self):
        self.assertNotIn("LANGUAGE", self._goodbye("en"))


class VoicePrefs(unittest.TestCase):
    def _relay(self, sid, messages=()):
        sent = []
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(json.dumps({"type": "session.updated"}))

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await queue.get()

        async def connect():
            return Upstream()

        with mock.patch.object(voice, "_connect", connect):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                first = ws.receive_json()
                if first.get("type") == "error":
                    return sent, first
                while first.get("type") != "ready":
                    first = ws.receive_json()
                for m in messages:
                    ws.send_text(json.dumps(m))
                    if m["type"] == "prefs":
                        while ws.receive_json().get("type") != "prefs_applied":
                            pass
                ws.send_text(json.dumps({"type": "end"}))
        return sent, None

    def test_relay_uses_the_chosen_voice_and_applies_a_language_change_mid_call(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach chess."], ["assistant", "What was hard?"]]})
        client.patch(f"/api/sessions/{sid}/preferences", json={"voice": "cedar"})
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": "en"})
        main._voice_starts.clear()
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": "en"})
        sent, err = self._relay(sid, [{"type": "prefs"}])
        self.assertIsNone(err)
        self.assertEqual(sent[0]["session"]["audio"]["output"]["voice"], "cedar")
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": "hinglish"})
        main._voice_starts.clear()
        sent, _ = self._relay(sid, [{"type": "prefs"}])
        updates = [e for e in sent if e["type"] == "session.update" and "Hinglish" in e["session"].get("instructions", "")]
        self.assertTrue(updates)  # new language applied without hanging up

    def test_text_only_language_refuses_voice_honestly(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach chess."]]})
        client.patch(f"/api/sessions/{sid}/preferences", json={"language": "ta"})
        main._voice_starts.clear()
        _, err = self._relay(sid)
        self.assertIn("not available in Tamil", err["message"])


class _Refused(Exception):
    """Stands in for websockets' InvalidStatus: carries .response.status_code like the real one."""

    def __init__(self, code):
        super().__init__(f"server rejected WebSocket connection: HTTP {code}")
        self.response = type("R", (), {"status_code": code})()


class VoiceFailures(unittest.TestCase):
    """The realtime provider refusing or failing must never break typing, leak details, or be hammered with retries."""

    def setUp(self):
        voice._block.update(code="", until=0.0, reason="")
        voice._budget.update(checked=0.0, known=False, unlimited=False, remaining=None, refused_at=None, refused_pending=False, busy=False)
        voice._preview_failed.clear()
        main._voice_starts.clear()
        self.calls = 0
        self.cache = tempfile.mkdtemp()

    def tearDown(self):
        voice._block.update(code="", until=0.0)
        voice._preview_failed.clear()

    def _provider(self, code=None, exc=None):
        async def connect(*a, **k):
            self.calls += 1
            raise exc or _Refused(code)
        return mock.patch.object(voice.websockets, "connect", connect)

    def _ws_error(self, sid):
        with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
            return ws.receive_json()

    def test_a_403_is_reported_kindly_not_retried_and_pauses_further_attempts(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach chess."]]})
        with self._provider(403), mock.patch.object(voice.asyncio, "sleep", mock.AsyncMock()):
            first = self._ws_error(sid)
            again = self._ws_error(sid)
        self.assertEqual(first["type"], "error")
        self.assertEqual(first["code"], "voice_denied")
        self.assertIn("temporarily unavailable", first["message"])
        for word in ("403", "OpenRouter", "key", "Realtime", "alpha"):
            self.assertNotIn(word, first["message"])  # no raw provider or credential details for students
        self.assertGreater(first["retry_after"], 0)
        self.assertEqual(again["code"], "voice_denied")
        self.assertEqual(self.calls, 1)  # refused once: the second attempt never reached the provider
        self.assertEqual(main._voice_starts[sid], 0)  # failed starts do not use up the reconnect allowance
        st = client.get("/api/voice/status").json()
        self.assertEqual(st["state"], "unavailable")
        self.assertEqual(client.get(f"/api/sessions/{sid}").json()["voice_status"]["code"], "voice_denied")
        self.assertEqual(client.get("/api/health").json()["voice_status"], "unavailable")

    def test_network_failures_are_retried_and_are_not_treated_as_a_refusal(self):
        sid = new_session({"college": "X", "turns": [["student", "I coach chess."]]})
        with self._provider(exc=OSError("connection reset")), mock.patch.object(voice.asyncio, "sleep", mock.AsyncMock()):
            err = self._ws_error(sid)
        self.assertEqual(err["code"], "voice_network")
        self.assertIn("Reconnect", err["message"])
        self.assertEqual(self.calls, 3)  # temporary problems get a few quick retries
        self.assertEqual(client.get("/api/voice/status").json()["state"], "ok")  # and do not block the next try

    def test_typed_chat_keeps_working_while_voice_is_refused(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What happened?"], ["student", "I coach chess."]]})
        with self._provider(403), mock.patch.object(voice.asyncio, "sleep", mock.AsyncMock()):
            self._ws_error(sid)
        with mock.patch.object(ai, "chat_text", return_value="What made you start coaching?"), \
                mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin")):
            client.post(f"/api/sessions/{sid}/messages", json={"role": "student", "content": "My cousin asked me to."})
            r = client.post(f"/api/sessions/{sid}/chat")
        self.assertEqual(r.status_code, 200)
        msgs = client.get(f"/api/sessions/{sid}").json()["messages"]
        self.assertEqual([m["content"] for m in msgs][-2:], ["My cousin asked me to.", "What made you start coaching?"])

    def test_previews_serve_cached_clips_and_fail_without_repeat_requests(self):
        os.makedirs(self.cache, exist_ok=True)
        with open(os.path.join(self.cache, "marin-en.wav"), "wb") as f:
            f.write(voice._wav(b"\x01\x00" * 24000))
        with mock.patch.object(voice, "PREVIEW_DIR", self.cache), self._provider(403):
            ok = client.get("/api/voice/preview", params={"voice_id": "marin", "lang": "en"})
            bad = client.get("/api/voice/preview", params={"voice_id": "cedar", "lang": "en"})
            again = client.get("/api/voice/preview", params={"voice_id": "sage", "lang": "hi"})
            status = client.get("/api/voice/status").json()
        self.assertEqual(ok.status_code, 200)  # an already-cached sample still plays while voice is refused
        self.assertEqual(ok.headers["content-type"], "audio/wav")
        self.assertEqual(bad.status_code, 503)
        self.assertEqual(bad.json()["detail"], "Voice samples are temporarily unavailable.")
        self.assertIn("Retry-After", bad.headers)
        self.assertEqual(again.status_code, 503)
        self.assertEqual(self.calls, 1)  # the refusal pauses requests for every voice
        self.assertIn("marin-en", status["cached_previews"])

    def test_a_failed_sample_is_not_requested_again_straight_away(self):
        with mock.patch.object(voice, "PREVIEW_DIR", self.cache), \
                self._provider(exc=OSError("down")), mock.patch.object(voice.asyncio, "sleep", mock.AsyncMock()):
            first = client.get("/api/voice/preview", params={"voice_id": "coral", "lang": "en"})
            calls = self.calls
            second = client.get("/api/voice/preview", params={"voice_id": "coral", "lang": "en"})
        self.assertEqual(first.status_code, 503)  # network failure after retries
        self.assertEqual(second.status_code, 502)
        self.assertEqual(self.calls, calls)  # no new provider request for the sample that just failed
        self.assertNotIn("down", second.text)


class _Refused403Body(_Refused):
    def __init__(self, code, body: bytes):
        super().__init__(code)
        self.response.body = body


BUDGET_BODY = b'{"error":{"message":"Remaining key, guardrail, or workspace budget is insufficient for this realtime session.","code":403}}'


class VoiceBudget(unittest.TestCase):
    """Provider refusals are logged with OpenRouter's real reason (secrets removed); the key budget is reported honestly."""

    def setUp(self):
        voice._block.update(code="", until=0.0, reason="")
        voice._budget.update(checked=0.0, known=False, unlimited=False, remaining=None, refused_at=None, refused_pending=False,
                             busy=False, warned=None)
        main._voice_starts.clear()
        self.calls = 0

    tearDown = setUp

    def _key(self, data):
        return mock.patch.object(voice, "_fetch_key_info", return_value=data)

    def _refuse(self, exc):
        async def connect(*a, **k):
            self.calls += 1
            raise exc
        return mock.patch.object(voice.websockets, "connect", connect)

    def _connect(self):
        return asyncio.run(voice._connect())

    def test_budget_refusal_is_logged_as_budget_with_the_provider_message(self):
        with self._key({"limit": 5, "limit_remaining": 0.92}), self._refuse(_Refused403Body(403, BUDGET_BODY)), \
                self.assertLogs("voice", "WARNING") as logs:
            with self.assertRaises(voice.VoiceUnavailable) as e:
                self._connect()
            voice.refresh_budget()
        text = "\n".join(logs.output)
        self.assertIn("insufficient key, guardrail or workspace budget", text)
        self.assertIn("Remaining key, guardrail, or workspace budget is insufficient", text)
        self.assertNotIn("no access to the Realtime", text)
        self.assertEqual(str(e.exception), voice.FRIENDLY["voice_denied"])  # students still see only the friendly line
        self.assertEqual(voice._block["reason"], "budget")
        self.assertEqual(voice._budget["refused_at"], 0.92)

    def test_access_refusal_is_told_apart_from_budget(self):
        body = b'{"error":{"message":"This model is not available for your key.","code":403}}'
        with self._refuse(_Refused403Body(403, body)), self.assertLogs("voice", "WARNING") as logs:
            with self.assertRaises(voice.VoiceUnavailable):
                self._connect()
        self.assertIn("no access to the Realtime (alpha) API", "\n".join(logs.output))
        self.assertEqual(voice._block["reason"], "access")

    def test_secrets_are_redacted_from_provider_messages(self):
        body = ('{"error":{"message":"Key %s or sk-or-v1-abcdef0123456789abcdef is over budget. Bearer abcdefghijklmnop"}}'
                % main.config.OPENROUTER_API_KEY).encode()
        with self._refuse(_Refused403Body(403, body)), self.assertLogs("voice", "WARNING") as logs:
            with self.assertRaises(voice.VoiceUnavailable):
                self._connect()
        text = "\n".join(logs.output)
        for secret in (main.config.OPENROUTER_API_KEY, "sk-or-v1-abcdef0123456789abcdef", "abcdefghijklmnop"):
            self.assertNotIn(secret, text)
        self.assertIn("[redacted]", text)

    def test_status_reports_budget_only_when_certain(self):
        cases = [  # (key info, refused at this level?, expected state)
            ({"limit": 5, "limit_remaining": 0.92}, True, "unavailable"),   # provider refused at this level: certain
            ({"limit": 5, "limit_remaining": 0.92}, False, "ok"),           # low, but not confirmed: just logged
            ({"limit": 5, "limit_remaining": 0}, False, "unavailable"),     # nothing left
            ({"limit": 5, "limit_remaining": 3.0}, True, "ok"),             # budget raised since the refusal
            ({"limit": None, "limit_remaining": None}, False, "ok"),        # unlimited key
            ({"limit": None, "limit_remaining": None, "effective_budget": {"remaining_usd": 0}}, False, "unavailable"),  # workspace budget
            (None, True, "ok"),                                             # check failed / timed out
            ({"unexpected": True}, True, "ok"),                             # unexpected data
            ({"limit": 5, "limit_remaining": "lots"}, True, "ok"),          # unexpected type
        ]
        for data, refused, want in cases:
            self.setUp()
            if refused:
                voice._budget["refused_at"] = 0.92
            with self._key(data), self.assertLogs("voice", "INFO"):
                voice.log.info("case %s", data)
                st = voice.status(wait=True)
            self.assertEqual(st["state"], want, data)
            if want == "unavailable":
                self.assertEqual(st["reason"], "budget")
                self.assertEqual(st["message"], voice.FRIENDLY["voice_denied"])

    def test_budget_is_checked_at_most_once_a_minute(self):
        with self._key({"limit": 5, "limit_remaining": 2.0}) as k:
            for _ in range(5):
                voice.status(wait=True)
            self.assertEqual(k.call_count, 1)
            voice._budget["checked"] -= voice.BUDGET_TTL_S + 1
            voice.status(wait=True)
            self.assertEqual(k.call_count, 2)

    def test_health_and_status_endpoints_report_budget(self):
        voice._budget["refused_at"] = 0.92
        with self._key({"limit": 5, "limit_remaining": 0.92}):
            st = client.get("/api/voice/status").json()
            health = client.get("/api/health").json()
        self.assertEqual((st["state"], st["reason"]), ("unavailable", "budget"))
        self.assertNotIn("0.92", json.dumps(st))  # no account figures in a public response
        self.assertEqual(health["voice_status"], "unavailable")

    def test_budget_estimate_never_blocks_a_real_connection_attempt(self):
        voice._budget.update(known=True, remaining=0.0, checked=time.time())  # status would say unavailable
        self.assertEqual(voice.status()["state"], "unavailable")
        with self._refuse(_Refused403Body(403, BUDGET_BODY)):
            with self.assertRaises(voice.VoiceUnavailable):
                self._connect()
        self.assertEqual(self.calls, 1)  # the attempt still reached the provider
        self.assertEqual(voice._block["code"], "voice_denied")  # and the 300 s pause still applies afterwards
        self.assertGreater(voice._block["until"] - time.time(), voice.DENIED_PAUSE_S - 5)

    def test_cached_samples_play_while_budget_is_insufficient(self):
        cache = tempfile.mkdtemp()
        with open(os.path.join(cache, "marin-en.wav"), "wb") as f:
            f.write(voice._wav(b"\x01\x00" * 24000))
        voice._budget.update(known=True, remaining=0.0, checked=time.time())
        with mock.patch.object(voice, "PREVIEW_DIR", cache), self._refuse(_Refused403Body(403, BUDGET_BODY)):
            r = client.get("/api/voice/preview", params={"voice_id": "marin", "lang": "en"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.calls, 0)


class NoRepeatedQuestions(unittest.TestCase):
    ECON = "Two bookings gave your help a clear result. What would you like to pursue in the future?"

    def setUp(self):  # the readiness check runs alongside each reply; keep it offline and "not ready"
        p = mock.patch.object(ai, "chat_json", return_value=readiness(challenge="thin"))
        p.start()
        self.addCleanup(p.stop)

    def test_reworded_repeats_are_caught_but_new_questions_are_not(self):
        earlier = ["You noticed a practical way to help Ramesh. What would you like to pursue in the future?"]
        self.assertTrue(ai.repeated_question(self.ECON, earlier))
        self.assertTrue(ai.repeated_question("Nice. What do you hope to pursue in future?", earlier))
        for new in ("What happened after the listing went online?", "How did Ramesh react when the first booking came?",
                    "Why did your parents hesitate?", "What did you learn?", "That makes sense."):
            self.assertFalse(ai.repeated_question(new, earlier), new)

    def test_ivy_sees_the_questions_she_already_asked(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What would you like to pursue in the future?"],
                                                      ["student", "I retook his photos the next morning."]]})
        with mock.patch.object(ai, "chat_text", return_value="How did Ramesh react to the new photos?") as m:
            client.post(f"/api/sessions/{sid}/chat")
        system = m.call_args[0][0]
        self.assertIn("QUESTIONS YOU HAVE ALREADY ASKED", system)
        self.assertIn("- What would you like to pursue in the future?", system)
        self.assertIn("did not answer one, do not ask it again straight away", system)

    def test_a_repeat_is_retried_with_the_question_named_and_the_retry_is_checked(self):
        turns = [["assistant", "You noticed a way to help. What would you like to pursue in the future?"],
                 ["student", "I retook the photos and wrote the description."]]
        sid = new_session({"college": "X", "turns": turns})
        with mock.patch.object(ai, "chat_text", side_effect=[self.ECON, "What happened after the listing went online?"]) as m:
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertEqual(r["content"], "What happened after the listing went online?")
        self.assertIn("YOUR DRAFT REPEATED A QUESTION YOU ALREADY ASKED", m.call_args_list[1][0][0])
        self.assertIn("What would you like to pursue in the future?", m.call_args_list[1][0][0])

    def test_a_stubborn_repeat_falls_back_to_the_readiness_question(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What would you like to pursue in the future?"],
                                                      ["student", "I retook the photos."]]})
        with SessionLocal() as db:
            s = db.get(BSession, sid)
            s.answers = {**(s.answers or {}), "_readiness": {"ready": False, "next_question": "What did Ramesh say when he saw the listing?"}}
            db.commit()
        with mock.patch.object(ai, "chat_text", side_effect=[self.ECON, self.ECON]):
            r = client.post(f"/api/sessions/{sid}/chat").json()
        self.assertEqual(r["content"], "What did Ramesh say when he saw the listing?")

    def test_career_explanation_is_given_once_per_field(self):
        sid = new_session({"college": "X", "turns": [["assistant", "What do you enjoy?"], ["student", "I want to study economics."]]})
        with mock.patch.object(ai, "chat_text", return_value="Economics studies choices. Which part interests you?") as m:
            client.post(f"/api/sessions/{sid}/chat")
            client.post(f"/api/sessions/{sid}/messages", json={"role": "student", "content": "I want to study economics, mostly markets."})
            client.post(f"/api/sessions/{sid}/chat")
        first, second = (c[0][0] for c in m.call_args_list[:1] + m.call_args_list[-1:])
        self.assertIn("THIS TURN: the student just mentioned", first)
        self.assertNotIn("THIS TURN: the student just mentioned", second)


if __name__ == "__main__":
    unittest.main()
