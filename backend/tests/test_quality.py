"""Server-side checks with a FAKE model and a throwaway SQLite database. No network, no API key, no real data.

These prove the gating, grounding, allocation and API behaviour. They do NOT measure how good the real model's
questions or reports are: use live_eval.py for that.

Run from backend/:  python -m unittest discover tests -v
"""
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

_tmp = tempfile.mkdtemp()
# Set before importing the app: python-dotenv never overrides variables that are already set.
os.environ.update(DATABASE_URL=f"sqlite:///{_tmp}/test.db", OPENROUTER_API_KEY="test-not-a-real-key",
                  OPENAI_API_KEY="", AI_REQUESTS_PER_MINUTE="1000")
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, interview, main, voice  # noqa: E402
from app.db import BSession, SessionLocal, init_db  # noqa: E402
from conversations import MANALI, MANALI_FULL, ROBOTICS  # noqa: E402

init_db()
client = TestClient(main.app)
KEYS = ["experience", "challenge", "learned", "character", "perspective", "college", "future"]
PROMPT = "How has your life experience contributed to your personal story and what you want to pursue at this college?"


def new_session(conv, limit=350, answers=None):
    sid = client.post("/api/sessions", json={"college": conv["college"], "prompt": PROMPT, "word_limit": limit}).json()["id"]
    for role, content in conv["turns"]:
        client.post(f"/api/sessions/{sid}/messages", json={"role": role, "content": content})
    client.patch(f"/api/sessions/{sid}/answers", json={"answers": answers or {"experience": "Helped a taxi driver in Manali."}})
    return sid


def assessment(evidence, **statuses):
    return {"areas": [{"key": k, "status": statuses.get(k, "ready"), "evidence": evidence.get(k, evidence["*"]),
                       "gap": f"gap-{k}", "next_question": f"question-{k}"} for k in KEYS]}


def post(sid, what, reply):
    def model(system, user):
        # the strategy endpoint also runs the readiness check: answer that one as the assessor would
        if what == "strategy" and "readiness assessor" in system:
            return assessment(REAL, future="thin")
        return reply

    with mock.patch.object(ai, "chat_json", side_effect=model) as m:
        r = client.post(f"/api/sessions/{sid}/{what}")
    assert r.status_code == 200, r.text
    return r.json(), m


REAL = {"*": "I asked him if I could list his homestay online"}


class Grounding(unittest.TestCase):
    def test_quotes(self):
        src = ["I was nervous because my parents said we should not get involved."]
        self.assertTrue(ai.grounded("my parents said we should not get involved", src))
        self.assertTrue(ai.grounded("I was nervous ... should not get involved", src))
        self.assertFalse(ai.grounded("my parents encouraged me to help", src))
        self.assertFalse(ai.grounded("nervous", src))
        self.assertFalse(ai.grounded("", src))


class Readiness(unittest.TestCase):
    def test_enough_without_every_category(self):
        sid = new_session(MANALI)
        r, _ = post(sid, "readiness", assessment(REAL, learned="missing", college="thin"))
        self.assertTrue(r["ready"])  # a described change covers reflection; college research is flagged, not blocking

    def test_thin_core_blocks_and_orders_next_question(self):
        sid = new_session(ROBOTICS)
        ev = {"*": "Our robot's arm kept failing"}
        r, _ = post(sid, "readiness", assessment(ev, challenge="thin", future="thin", college="missing"))
        self.assertFalse(r["ready"])
        self.assertEqual(r["next_question"], "question-challenge")

    def test_single_thin_experience_is_not_ready(self):  # the old rule passed this
        r, _ = post(new_session(MANALI), "readiness", assessment(REAL, experience="thin"))
        self.assertFalse(r["ready"])

    def test_filled_fields_alone_are_not_evidence(self):
        full = {k: "Some generic text that fills the box." for k, _ in main.config.ANSWER_KEYS}
        r, _ = post(new_session(ROBOTICS, answers=full), "readiness",
                    assessment({"*": "I redesigned the gripper overnight and we won"}))
        self.assertFalse(r["ready"])
        self.assertTrue(all(a["status"] == "thin" for a in r["areas"]))

    def test_coach_questions_are_not_evidence(self):
        r, _ = post(new_session(ROBOTICS), "readiness", assessment({"*": "What did you yourself do about the arm"}))
        self.assertFalse(r["ready"])


def strategy_reply():
    q = lambda point, quote: {"point": point, "quote": quote}
    return {
        "central_theme": "Finding what is unseen: listing Ramesh's homestay.",
        "why_this_story": "You acted.", "main_message": "May suggest initiative.", "strongest_story": "Manali homestay.",
        "story_depth": {"level": "established", "reason": "concrete"},
        "scene": [q("Taxi driver Ramesh in Manali", "family trip to Manali our taxi driver, Ramesh")],
        "actions_and_decisions": [q("Retook the photos", "I retook them the next morning")],
        "turning_point": q("Parents advised against it", "my parents said we should not get involved"),
        "outcome": q("Two bookings", "He got two bookings before we left"),
        "reflection": {"text": "You changed what helping means.", "source": "said",
                       "quote": "Before I used to think helping meant giving money"},
        "character_and_values": [
            {"trait": "Initiative", "source": "said", "quote": "I asked him if I could list his homestay online",
             "explanation": "You offered."},
            {"trait": "Leadership", "source": "inferred", "quote": "I led a team of ten volunteers", "explanation": "x"}],
        "confirmed_facts": [q("Won a national award", "I won a national award")],
        "college_connection": q("Loves the Young India Fellowship", "I love the Young India Fellowship"),
        "future_goals_connection": q("Study economics", "I want to study economics"),
        "missing_information": ["What did Ramesh say?"],
    }


class Report(unittest.TestCase):
    def test_grounded_details_and_no_fabrication(self):
        d, m = post(new_session(MANALI), "strategy", strategy_reply())
        self.assertIn("Ramesh", d["scene"][0])
        self.assertIn("you said", d["turning_point"])
        self.assertEqual(d["story_depth"]["level"], "established")
        self.assertEqual(len(d["character_and_values"]), 1)
        self.assertIn("Ivy’s inference", d["character_and_values"][0])  # student never said "initiative"
        self.assertEqual(d["confirmed_facts"], [])  # unverifiable claim demoted
        self.assertIn("Won a national award", [x["claim"] for x in d["supported_interpretations"]])
        self.assertIn("not yet told", d["college_connection"])
        self.assertNotIn("Fellowship", d["college_connection"])
        self.assertIn("Ashoka", d["college_research_needed"][0])

    def test_inferred_reflection_is_labelled(self):
        reply = strategy_reply()
        reply["reflection"] = {"text": "You became confident.", "source": "said", "quote": "I became very confident"}
        d, _ = post(new_session(MANALI), "strategy", reply)
        self.assertTrue(d["reflection"].startswith("Ivy’s inference"))
        self.assertEqual(d["story_depth"]["level"], "developing")
        self.assertTrue(d["central_theme"].startswith("Possible theme:"))

    def test_long_answers_are_not_truncated(self):
        long = {"college": "X", "turns": [["student", "detail " * 300 + "the final important detail"]]}
        _, m = post(new_session(long), "strategy", {})
        self.assertIn("the final important detail", m.call_args[0][1])

    def test_junk_model_output_does_not_crash(self):
        sid = new_session(MANALI)
        post(sid, "strategy", {"scene": "x", "reflection": [1], "character_and_values": ["a"], "story_depth": "?"})
        post(sid, "outline", {"sections": "nope"})


class OutlinePlan(unittest.TestCase):
    def test_allocation_grounding_and_edit_round_trip(self):
        sid = new_session(MANALI)
        post(sid, "strategy", strategy_reply())
        reply = {"sections": [{"purpose": f"p{i}", "discuss": "Ramesh", "transition": "t", "to_gather": [],
                               "details": [{"point": "Photos", "quote": "His phone photos were too dark"},
                                           {"point": "Award", "quote": "I won an award"}]} for i in range(5)]}
        o, _ = post(sid, "outline", reply)
        self.assertEqual([x["words"] for x in o["sections"]], [45, 90, 75, 90, 50])
        self.assertEqual(o["total_words"], 350)
        self.assertEqual(len(o["sections"][3]["details"]), 1)
        self.assertEqual(o["sections"][3]["to_gather"], ["Confirm before using: Award"])
        put = client.put(f"/api/sessions/{sid}/outline", json={"sections": o["sections"], "narrative_flow": ""})
        self.assertEqual(put.status_code, 200)
        self.assertEqual(put.json()["sections"][0]["purpose"], "p0")

    def test_other_limits_sum_exactly(self):
        for n in range(50, 1001):
            self.assertEqual(sum(main.allocate(n)), n)

    def test_old_saved_outline_still_accepted(self):
        sid = new_session(MANALI)
        old = [{"title": "A", "words": 350, "discuss": "d", "details": [], "transition": "t"}]
        self.assertEqual(client.put(f"/api/sessions/{sid}/outline", json={"sections": old}).status_code, 200)


class TypedAndVoice(unittest.TestCase):
    def test_typed_turn(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_text", return_value="Next question?") as m:
            self.assertEqual(client.post(f"/api/sessions/{sid}/chat").json()["content"], "Next question?")
        system = m.call_args[0][0]
        self.assertIn("BACKEND READINESS: NOT READY", system)
        self.assertNotIn("{", system)

    def test_coach_gets_only_blocking_gaps_in_priority_order(self):
        sid = new_session(MANALI)
        post(sid, "readiness", assessment(REAL, college="thin", future="missing", challenge="thin"))
        with SessionLocal() as db:
            text = ai.coach_instructions(db.get(BSession, sid))
        self.assertLess(text.index("gap-challenge"), text.index("gap-future"))
        self.assertNotIn("gap-college", text)

    def test_voice_relay_sends_instructions(self):
        sent = []

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                raise StopAsyncIteration

        async def connect():
            return Upstream()

        sid = new_session(MANALI)
        with mock.patch.object(voice, "_connect", connect):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "closed":
                    pass
        session = sent[0]["session"]
        self.assertIn("Ramesh", session["instructions"])
        self.assertEqual(session["audio"]["input"]["turn_detection"]["type"], "semantic_vad")


def chat(sid, model_reply="Next question?"):
    with mock.patch.object(ai, "chat_text", return_value=model_reply):
        return client.post(f"/api/sessions/{sid}/chat").json()["content"]


def say(sid, text):
    client.post(f"/api/sessions/{sid}/messages", json={"role": "student", "content": text})


class Consistency(unittest.TestCase):
    def test_interview_ends_and_review_share_one_verdict(self):
        sid = new_session(MANALI_FULL, answers={"experience": ""})  # both halves of the interview covered
        with mock.patch.object(ai, "chat_json", return_value=assessment(REAL)) as model:
            with mock.patch.object(ai, "chat_text", return_value="should not be asked") as text_model:
                r = client.post(f"/api/sessions/{sid}/chat").json()
            self.assertTrue(r["complete"])  # enough evidence: the interview closes instead of asking more
            self.assertEqual(r["reason"], "enough_information")
            self.assertEqual(r["content"], interview.closing_message("enough_information"))
            # For speed the reply is drafted while the readiness check runs; once the check says ready, it is never shown.
            self.assertNotIn("should not be asked", json.dumps(client.get(f"/api/sessions/{sid}").json()))
            client.patch(f"/api/sessions/{sid}/answers", json={"answers": {"experience": ""}})  # unchanged save
            self.assertTrue(client.post(f"/api/sessions/{sid}/readiness").json()["ready"])
            cov = client.post(f"/api/sessions/{sid}/coverage").json()
        self.assertEqual(model.call_count, 1)
        self.assertTrue(cov["ready"])
        self.assertEqual(len(cov["categories"]), 8)

    def test_model_cannot_offer_early(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", return_value=assessment(REAL, challenge="thin")):
            self.assertEqual(chat(sid, "I think I have enough information now."), "question-challenge")

    def test_later_check_cannot_withdraw_accepted_evidence(self):
        sid = new_session(MANALI)
        self.assertTrue(post(sid, "readiness", assessment(REAL))[0]["ready"])
        say(sid, "Yes, let's prepare it.")
        self.assertTrue(post(sid, "readiness", assessment(REAL, challenge="thin"))[0]["ready"])

    def test_partial_college_evidence_is_not_lost(self):
        sid = new_session(MANALI)
        self.assertTrue(post(sid, "readiness", assessment(REAL, college="thin"))[0]["ready"])
        say(sid, "Okay.")
        self.assertTrue(post(sid, "readiness", assessment(REAL, college="missing"))[0]["ready"])

    def test_readiness_failure_never_marks_ready_and_is_not_cached(self):
        sid = new_session(MANALI)
        with mock.patch.object(ai, "chat_json", side_effect=RuntimeError("provider down")):
            self.assertEqual(client.post(f"/api/sessions/{sid}/readiness").status_code, 502)
            self.assertEqual(client.post(f"/api/sessions/{sid}/strategy").status_code, 502)
            self.assertEqual(chat(sid), "Next question?")  # chat carries on, without an offer
        with mock.patch.object(ai, "chat_json", return_value={}):
            self.assertEqual(client.post(f"/api/sessions/{sid}/readiness").status_code, 502)
        with SessionLocal() as db:
            self.assertNotIn("_readiness", db.get(BSession, sid).answers)
        self.assertTrue(post(sid, "readiness", assessment(REAL))[0]["ready"])

    def test_ready_verdict_needs_no_more_model_calls(self):
        sid = new_session(MANALI)
        post(sid, "readiness", assessment(REAL))
        say(sid, "One more thing about the homestay.")
        _, model = post(sid, "coverage", {})
        self.assertEqual(model.call_count, 0)

    def test_simultaneous_checks_make_one_model_call(self):
        sid = new_session(MANALI)

        def slow(*_):
            time.sleep(0.3)
            return assessment(REAL)

        with mock.patch.object(ai, "chat_json", side_effect=slow) as model:
            threads = [threading.Thread(target=client.post, args=(f"/api/sessions/{sid}/readiness",)) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(model.call_count, 1)

    def test_edit_saved_during_a_check_survives(self):
        sid = new_session(MANALI)

        def edit_meanwhile(*_):
            client.patch(f"/api/sessions/{sid}/answers", json={"answers": {"future": "Public policy."}})
            return assessment(REAL)

        with mock.patch.object(ai, "chat_json", side_effect=edit_meanwhile):
            client.post(f"/api/sessions/{sid}/readiness")
        with SessionLocal() as db:
            s = db.get(BSession, sid)
            self.assertEqual(s.answers["future"], "Public policy.")
            self.assertFalse(ai.verdict_is_ready(s))  # judged before the edit, so it does not count

    def test_extraction_keeps_edits_and_ai_notes_are_not_the_students_words(self):
        sid = new_session(MANALI, answers={"future": "I want to study public policy."})
        post(sid, "extract", {"future": "Economics", "college": "Loves the famous research labs"})
        with SessionLocal() as db:
            s = db.get(BSession, sid)
            self.assertEqual(s.answers["future"], "I want to study public policy.")
            sources = main._student_sources(s)
        self.assertTrue(ai.grounded("study public policy", sources))
        self.assertFalse(ai.grounded("famous research labs", sources))

    def test_replaced_strategy_and_new_information_are_not_shown_as_current(self):
        sid = new_session(MANALI)
        post(sid, "readiness", assessment(REAL))
        post(sid, "strategy", strategy_reply())
        post(sid, "outline", {"sections": []})
        data = client.get(f"/api/sessions/{sid}").json()
        self.assertFalse(data["strategy_stale"])
        self.assertIsNotNone(data["outline"])
        say(sid, "Ramesh got a third booking.")
        self.assertTrue(client.get(f"/api/sessions/{sid}").json()["strategy_stale"])
        post(sid, "strategy", strategy_reply())
        data = client.get(f"/api/sessions/{sid}").json()
        self.assertFalse(data["strategy_stale"])
        self.assertIsNone(data["outline"])  # the old plan belonged to the replaced strategy

    def test_greeting_only_at_the_start_and_never_in_a_voice_update(self):
        sid = new_session(ROBOTICS)
        with SessionLocal() as db:
            s = db.get(BSession, sid)
            self.assertIn("Opening:", ai.coach_instructions(s))
            for text in (ai.coach_instructions(s, started=True), ai.coach_instructions(s, list(s.messages)),
                         ai.coach_instructions(s, [], mid_call=True)):
                self.assertNotIn("Opening:", text)

    def test_editing_notes_forces_a_fresh_check(self):
        sid = new_session(MANALI)
        post(sid, "readiness", assessment(REAL))
        client.patch(f"/api/sessions/{sid}/answers", json={"answers": {"future": "Not sure yet."}})
        with SessionLocal() as db:
            self.assertFalse(ai.verdict_is_ready(db.get(BSession, sid)))
        self.assertFalse(post(sid, "readiness", assessment(REAL, future="thin"))[0]["ready"])

    def test_coverage_is_not_a_count_of_filled_fields(self):
        full = {k: "Some text." for k, _ in main.config.ANSWER_KEYS}
        cov, _ = post(new_session(ROBOTICS, answers=full), "coverage", assessment({"*": "no such words here at all"}))
        self.assertEqual((cov["covered"], cov["ready"]), (0, False))

    def test_regenerate_uses_latest_answers_and_readiness(self):
        sid = new_session(MANALI)
        replies = [assessment(REAL), strategy_reply()]
        with mock.patch.object(ai, "chat_json", side_effect=replies):
            client.post(f"/api/sessions/{sid}/strategy")
        client.patch(f"/api/sessions/{sid}/answers", json={"answers": {"future": "I now want to study public policy."}})
        replies = [assessment(REAL, future="thin"), strategy_reply()]
        with mock.patch.object(ai, "chat_json", side_effect=replies) as model:
            d = client.post(f"/api/sessions/{sid}/strategy").json()
        context = model.call_args[0][1]
        self.assertIn("public policy", context)
        self.assertIn("gap-future", context)
        self.assertEqual(d["missing_information"][0], "gap-future")
        self.assertEqual(d["version"], 2)

    def test_extract_keeps_verdict_and_edit_count(self):
        sid = new_session(MANALI)
        post(sid, "readiness", assessment(REAL))
        post(sid, "extract", {"experience": "Manali homestay listing."})
        with SessionLocal() as db:
            self.assertTrue(ai.verdict_is_ready(db.get(BSession, sid)))

    def test_live_voice_gets_the_new_verdict(self):
        sent = []

        class Upstream:
            async def send(self, raw):
                sent.append(json.loads(raw))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not hasattr(self, "started"):
                    self.started = True
                    return json.dumps({"type": "session.updated"})
                await asyncio.sleep(30)

        async def connect():
            return Upstream()

        sid = new_session(MANALI)
        with mock.patch.object(voice, "_connect", connect), mock.patch.object(ai, "chat_json", return_value=assessment(REAL)):
            with client.websocket_connect(f"/api/voice/ws?session_id={sid}", headers={"origin": "http://localhost:3000"}) as ws:
                while ws.receive_json().get("type") != "ready":
                    pass
                ws.send_text(json.dumps({"type": "text", "text": "He still messages me about bookings."}))
                for _ in range(100):
                    updates = [x for x in sent if x["type"] == "session.update"]
                    if len(updates) > 1:
                        break
                    time.sleep(0.05)
                ws.send_text(json.dumps({"type": "end"}))
        self.assertIn("BACKEND READINESS: NOT READY", updates[0]["session"]["instructions"])
        self.assertIn("BACKEND READINESS: READY", updates[-1]["session"]["instructions"])


if __name__ == "__main__":
    unittest.main()
