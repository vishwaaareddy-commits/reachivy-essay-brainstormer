"""Run the test conversations through the REAL text model and print what Ivy would do. Costs a few API calls.

Uses the API key the app already uses (read by app.config; never printed). Uses a throwaway SQLite database,
so no real session data is touched. Run from backend/:

    python tests/live_eval.py                  # both built-in conversations
    python tests/live_eval.py mine.json "College name"
"""
import json
import os
import sys
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/eval.db"
here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [here, os.path.dirname(here)]

from app import ai, config, main  # noqa: E402
from app.db import BSession, Message, SessionLocal, init_db  # noqa: E402
from conversations import MANALI, ROBOTICS  # noqa: E402

PROMPT = ("How has your life experience contributed to your personal story—your character, values, perspectives, or "
          "skills—and what you want to pursue at (this college)?")


def run(name, conv, db):
    s = BSession(college=conv["college"], prompt=PROMPT, word_limit=350, answers={})
    db.add(s)
    db.commit()
    print(f"\n======== {name} ========")
    # Ivy's next turn after each student turn, going through the same backend readiness check as the app.
    history = []
    for role, content in conv["turns"]:
        history.append({"role": "user" if role == "student" else "assistant", "content": content})
        db.add(Message(session_id=s.id, role=role, content=content))
        if role == "student":
            db.commit()
            verdict = main._current_readiness(db, s) if len(history) >= 2 * main.MIN_TURNS_TO_ASSESS - 1 else None
            reply = ai.OFFER if ai.verdict_is_ready(s) else ai.chat_text(ai.coach_instructions(s), history)
            print(f"\nSTUDENT: {content}\n  READY: {bool(verdict and verdict['ready'])}\n  IVY WOULD SAY: {reply}")
    db.commit()
    db.refresh(s)
    notes = main._run_extract(s)
    db.refresh(s)
    s.answers = {**s.answers, **notes}
    db.commit()
    for title, result in (("READINESS", main.readiness(s.id, db)), ("STRATEGY", main.make_strategy(s.id, db)),
                          ("OUTLINE", main.make_outline(s.id, db))):
        print(f"\n--- {title} ---\n{json.dumps(result, indent=2, ensure_ascii=False)}")


if __name__ == "__main__":
    if config.MOCK_MODE:
        sys.exit("No API key found, so there is no real model to evaluate.")
    init_db()
    with SessionLocal() as db:
        if len(sys.argv) > 1:
            with open(sys.argv[1], encoding="utf-8") as f:
                run(sys.argv[1], {"college": sys.argv[2] if len(sys.argv) > 2 else "Ashoka University", "turns": json.load(f)}, db)
        else:
            run("Manali (invented)", MANALI, db)
            run("Robotics, vague (invented)", ROBOTICS, db)
