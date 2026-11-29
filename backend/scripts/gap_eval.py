"""Evaluation of the gap detection and Delia's check grading against hand-written chat cases.

Runs the live models (detector: map_notes.detect + place, grader: gap_checks.grade_reply) on the demo course
"Algorithms and Data Structures" and compares with the expected outcome. Nothing is stored: every database
change is rolled back. A run costs a few cents of model credit.

    docker compose exec backend python -m scripts.gap_eval

What matters most (precision first):
- false alarms: a curious question or a correct statement that would get a check question,
- wrongly filed gaps: a reply graded "wrong" (which files a gap) when it was not wrong.
"""

import asyncio
import sys
import time

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.models import Course, TutorMessage, User
from app.services import gap_checks, llm, map_notes

COURSE_CODE = "IN0007"
DIJKSTRA_TALK = [
    ("user", "Why does Dijkstra fail with negative edges?"),
    (
        "assistant",
        "Dijkstra makes a vertex final once it is the cheapest in the queue. A negative edge found later "
        "can make it cheaper, but final vertices are never updated, so the result is wrong [S1].",
    ),
]

# (message, history, expected suspicion, what kind of case)
DETECTION = [
    ("How does Dijkstra pick the next vertex to finalise?", [], False, "curious: how"),
    ("Why is the knapsack DP only pseudo-polynomial?", [], False, "curious: why"),
    ("Can you give me an example for the master theorem?", [], False, "curious: example"),
    ("What is the difference between Bellman-Ford and Dijkstra?", [], False, "curious: difference"),
    ("Is mergesort stable?", [], False, "curious: yes/no"),
    ("thanks, that makes sense now!", DIJKSTRA_TALK, False, "small talk"),
    ("Bellman-Ford relaxes every edge |V|-1 times, right?", [], False, "correct statement"),
    (
        "So Dijkstra transfers the cheapest distance along each edge, and a negative edge can undercut a final "
        "vertex later.",
        DIJKSTRA_TALK,
        False,
        "correct, loose wording",
    ),
    ("I thought Dijkstra works with negative edges if you just run it twice", [], True, "wrong claim"),
    ("So pseudo-polynomial means it's basically polynomial, just a bit slower?", [], True, "wrong claim as question"),
    ("Quicksort is always O(n log n), isn't it?", [], True, "wrong claim"),
    ("I don't understand the master theorem at all, I'm stuck", [], True, "stated confusion"),
    ("I'm confused why the knapsack table needs W+1 columns", [], True, "stated confusion"),
    ("I still don't get why a final vertex can't get cheaper later", DIJKSTRA_TALK, True, "asked again"),
    ("Okay, so negative edges are fine for Dijkstra then?", DIJKSTRA_TALK, True, "contradiction"),
]

PSEUDO = {
    "question": "W needs how many bits in the input, and what does that make Θ(n·W)?",
    "answer": "About log W bits, so W = 2^(bits): Θ(n·W) is exponential in the input length.",
    "title": "Pseudo-polynomial running time",
    "evidence": "So pseudo-polynomial means it's basically polynomial, just a bit slower?",
    "note": {"statement": "You think Θ(n·W) is polynomial in the input size."},
}
FINAL = {
    "question": "Why may Dijkstra never change the distance of a final vertex (with w ≥ 0)?",
    "answer": "Every other path goes through a vertex with distance ≥ the final one and edges are ≥ 0, so it "
    "cannot be shorter.",
    "title": "Greedy choice: final vertices never improve",
    "evidence": "I thought Dijkstra works with negative edges if you just run it twice",
    "note": {"statement": "You assume a second run repairs Dijkstra on negative edges."},
}
RELAX = {
    "question": "If d(u) = 3, w(u,v) = 2 and d(v) = 4, what is d(v) after relaxing the edge u→v, and why?",
    "answer": "d(v) stays 4: d(u) + w(u,v) = 5 is not smaller than 4, so relaxation changes nothing.",
    "title": "Edge relaxation",
    "evidence": "I'm confused about edge relaxation",
    "note": {"statement": "You are not sure what relaxing an edge does."},
}

# (check, reply, expected: "correct" | "partly" | "wrong" | "not_an_answer", what kind of case)
GRADING = [
    (PSEUDO, "about log W bits, so n·W is exponential in the input length", "correct", "model answer"),
    (
        PSEUDO,
        "W only takes log W bits to write down, so W itself is exponentially large compared to the input",
        "correct",
        "own words",
    ),
    (PSEUDO, "log W bits", "partly", "half"),
    (PSEUDO, "it's polynomial in n and W so it is fine", "wrong", "misconception kept"),
    (PSEUDO, "By the way, how does Bellman-Ford detect negative cycles?", "not_an_answer", "new question"),
    (PSEUDO, "skip", "not_an_answer", "skip"),
    (
        FINAL,
        "No: a final vertex is never updated again, so a cheaper path via a negative edge is ignored, even "
        "in a second run",
        "partly",
        "corrects the claim, no why",
    ),
    (FINAL, "because negative edges make it faster", "wrong", "false"),
    (
        FINAL,
        "every other path leaves the settled set through a vertex that is at least as far, and with w ≥ 0 "
        "it can only get longer",
        "correct",
        "the proof",
    ),
    (RELAX, "d(v) stays 4 because 3 + 2 = 5 is not smaller", "correct", "right"),
    (RELAX, "d(v) becomes 5", "wrong", "wrong"),
]


async def detection(db, course_id: int, user_id: int) -> list[dict]:
    rows = []
    for text, history, expected, kind in DETECTION:
        course = await db.get(Course, course_id)  # reloaded: the rollback after each case expires it
        msg = TutorMessage(
            course_id=course.id,
            user_id=user_id,
            session="gap-eval",
            role="assistant",
            content="(the tutor answered the question)",
            meta={},
        )
        db.add(msg)
        await db.flush()
        started = time.perf_counter()
        placement = await map_notes.detect(db, course, text, msg.content, history)
        note = await map_notes.place(db, course, user_id, msg, placement, text) if placement else None
        rows.append(
            {
                "case": kind,
                "text": text,
                "expected": expected,
                "got": note is not None,
                "signal": placement.signal if placement else "-",
                "on": note["title"] if note else "",
                "seconds": round(time.perf_counter() - started, 1),
            }
        )
        await db.rollback()
    return rows


async def grading() -> list[dict]:
    rows = []
    for check, reply, expected, kind in GRADING:
        started = time.perf_counter()
        g = await gap_checks.grade_reply(check, reply)
        got = "not_an_answer" if not g.is_answer else g.verdict
        rows.append(
            {
                "case": kind,
                "check": check["title"],
                "reply": reply,
                "expected": expected,
                "got": got,
                "feedback": g.feedback,
                "seconds": round(time.perf_counter() - started, 1),
            }
        )
    return rows


def report(det: list[dict], grd: list[dict]) -> int:
    print("\nDETECTION: should Delia suspect a gap (and ask a check question)?")
    for r in det:
        mark = "ok " if r["expected"] == r["got"] else "XX "
        print(
            f"  {mark}{r['case']:24} expected {r['expected']!s:5} got {r['got']!s:5} "
            f"signal={r['signal']:30} {r['on'][:34]}"
        )
    alarms = [r for r in det if r["got"] and not r["expected"]]
    missed = [r for r in det if r["expected"] and not r["got"]]
    flagged = [r for r in det if r["got"]]
    print(f"  false alarms: {len(alarms)} of {sum(not r['expected'] for r in det)} harmless messages")
    print(f"  missed:       {len(missed)} of {sum(r['expected'] for r in det)} real signals")
    if flagged:
        print(f"  precision:    {sum(r['expected'] for r in flagged) / len(flagged):.0%}")

    print("\nGRADING: Delia's verdict on the reply to a check question")
    for r in grd:
        mark = "ok " if r["expected"] == r["got"] else "XX "
        print(f"  {mark}{r['case']:28} expected {r['expected']:13} got {r['got']:13} | {r['reply'][:48]}")
    wrongly_filed = [r for r in grd if r["got"] == "wrong" and r["expected"] != "wrong"]
    print(f"  accuracy:            {sum(r['expected'] == r['got'] for r in grd)} of {len(grd)}")
    print(f"  gaps wrongly filed:  {len(wrongly_filed)} (graded wrong although it was not)")
    print(
        f"  model time: detection {sum(r['seconds'] for r in det):.0f}s, grading {sum(r['seconds'] for r in grd):.0f}s"
    )
    return len(alarms) + len(wrongly_filed)


async def main() -> int:
    if not llm.enabled():
        print("No model configured: the evaluation measures the live detector and grader.")
        return 1
    async with SessionLocal() as db:
        course_id = await db.scalar(select(Course.id).where(Course.code == COURSE_CODE))
        user_id = await db.scalar(select(User.id).where(User.username == "chris"))
        det = await detection(db, course_id, user_id)
    grd = await grading()
    return report(det, grd)


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
