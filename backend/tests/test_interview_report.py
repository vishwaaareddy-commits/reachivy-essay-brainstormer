"""Interview stopping, suggestions, analysis, report generation, editing and PDF download.
FAKE model and a throwaway SQLite database: no network, no API key. Run from backend/:  python -m unittest discover tests -v
"""
import asyncio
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
from conversations import MANALI, ROBOTICS  # noqa: E402

init_db()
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
        s = load(new_session(MANALI))  # 5 student answers
        self.assertEqual(interview.stop_reason(s, ready=True), "enough_information")
        self.assertIsNone(interview.stop_reason(s, ready=False))  # still going: nothing says stop
        self.assertEqual(interview.stop_reason(s, now=datetime.utcnow() + timedelta(minutes=10)), "time_limit")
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
        self.assertIn("Do NOT ask about the college", text)
        self.assertIn("let's finish", text)
        self.assertIn("6-8 minutes", text)
        self.assertIn("INTERVIEW PROGRESS", text)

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

        sid = new_session(MANALI)  # enough evidence once the check runs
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
        sid = new_session(MANALI)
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


if __name__ == "__main__":
    unittest.main()
