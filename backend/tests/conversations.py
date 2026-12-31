"""Test conversations. Both are INVENTED for testing; neither is a real student's transcript.

To evaluate a real one (e.g. your own Manali test), save it as JSON: [["assistant", "..."], ["student", "..."], ...]
and pass the file to live_eval.py.
"""

MANALI = {
    "college": "Ashoka University",
    "turns": [
        ["assistant", "What's an experience that has shaped who you are?"],
        ["student", "Last May on a family trip to Manali our taxi driver, Ramesh, told us the landslide had closed his village "
                    "road and he had not earned anything for three weeks."],
        ["assistant", "What did you do after he told you that?"],
        ["student", "I asked him if I could list his homestay online because he had no listing anywhere. I was nervous because "
                    "my parents said we should not get involved."],
        ["assistant", "What happened when you tried?"],
        ["student", "His phone photos were too dark so I retook them the next morning, wrote the description in English and "
                    "showed him how to reply to messages. He got two bookings before we left."],
        ["assistant", "Did this change anything in how you act?"],
        ["student", "Before I used to think helping meant giving money. Now I ask what someone already has that is not being seen."],
        ["assistant", "What do you want to study?"],
        ["student", "I want to study economics because I want to understand why people like Ramesh are cut off from customers."],
    ],
}

# The same story carried through the career-and-future half of the interview (10 answers: 5 per stage).
MANALI_FULL = {
    "college": MANALI["college"],
    "turns": MANALI["turns"] + [
        ["assistant", "Economics can lead to development work, market research or public policy. Which of those draws you?"],
        ["student", "Development economics, because I want to work on how small businesses in villages reach customers."],
        ["assistant", "What kind of work do you enjoy day to day?"],
        ["student", "I like talking to people and then working with the numbers to see what is really going on."],
        ["assistant", "Where do you see yourself after college?"],
        ["student", "Maybe at a policy research organisation, and one day starting something that helps small homestays get bookings."],
        ["assistant", "What skills do you think that kind of work needs?"],
        ["student", "Statistics and economics, and being able to talk to people like Ramesh without making them feel judged."],
        ["assistant", "Which courses would help you build those?"],
        ["student", "An economics degree with statistics, and maybe a short course in field research methods."],
    ],
}

# Vague on purpose: Ivy and the readiness check must NOT treat this as enough.
ROBOTICS = {
    "college": "BITS Pilani",
    "turns": [
        ["assistant", "What's an experience that has shaped who you are?"],
        ["student", "I was in the school robotics team and it taught me teamwork."],
        ["assistant", "Tell me about one moment from the team that mattered."],
        ["student", "Our robot's arm kept failing before the regional round."],
        ["assistant", "What did you yourself do about the arm?"],
        ["student", "We all worked on it and it was a good experience. I want a high package job."],
    ],
}
