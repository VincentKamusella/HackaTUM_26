"""Study Pal mode of the chatbot (agents/chatbot.py): the student explains, the chatbot asks one question at a time.

Specified in chatbot_harness.md (A6, B3-B5). Per student turn:
1. the analysing agent silently checks the explanation against the course sources (`ANALYST`),
2. the turn policy picks one move (listen, probe, repair level 1-4, refer to material, wrap up),
3. the peer agent (`PAL`) phrases it as a short peer reply; guardrails enforce one question, peer voice,
   no generic praise and no homework results.

Study Pal runs inside the normal chats: a chat can switch to Study Pal, which starts a segment (its first
message carries the setup), and can switch back to Tutor at any time. Study Pal messages have mode "study_pal".
The analysis, the claim ledger and the repair state stay in the server-side message meta; the API schema strips
them (schemas.TutorMessageOut), so the client only sees the reply, the state and a source hint.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst, chatbot, harness
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.tools import SEARCH_LECTURE, page_hit, register, source_block, sources
from app.models import Course, TutorMessage
from app.services.dialog_service import key_points, point_covered
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, best_topic_hit, course_idf, is_homework_question, relevant_hits, retrieve

MODE_NAME = "study_pal"
DEPTHS = ("rough", "solid", "almost_exam_ready")
REPAIR_MAX = 4
MAX_TURNS = 14  # student turns before Study Pal offers to wrap up
MIN_TURNS_BEFORE_WRAP_UP = 2
MAX_SENTENCES = 4

Verdict = Literal["sound", "partly_sound", "unclear", "misconception", "not_covered", "uncertain"]
Move = Literal["listen", "probe", "repair_1", "repair_2", "repair_3", "repair_4", "refer_to_material", "wrap_up"]

# --- structured outputs ------------------------------------------------------------------------


class Claim(BaseModel):
    student_claim: str = Field(description="The claim in the student's own words, short")
    status: Literal["correct", "unsound", "unclear", "not_covered", "uncertain"]
    reason: str = Field(description="One concise, course-grounded reason")
    source_refs: list[str] = Field(
        description='Source refs like "S1" that back the status; empty only if uncertain/not_covered'
    )


class Link(BaseModel):
    from_claim: str
    to_claim: str
    status: Literal["follows", "missing_link", "contradiction", "uncertain"]
    root_cause: Literal["wording_issue", "missing_condition", "gap", "misconception", "none"]


class Analysis(BaseModel):
    verdict: Verdict
    claims: list[Claim]
    reasoning_links: list[Link]
    missing_essentials: list[str] = Field(description="Essential course points the student has not explained yet")
    highest_priority: str = Field(description="The one point Study Pal should probe next")
    suggested_move: Move
    confidence: Literal["high", "medium", "low"]


class PalReply(BaseModel):
    spoken_reply: str = Field(description="What Study Pal says: plain conversational text, 1-3 short sentences")


# --- language ----------------------------------------------------------------------------------

_DE = {"und", "ist", "die", "der", "das", "nicht", "weil", "dass", "wenn", "auch", "ich", "es", "wird", "man", "eine"}


def detect_language(text: str, default: str = "en") -> str:
    words = re.findall(r"[a-zäöüß]+", text.lower())
    if len(words) < 4:
        return default
    return "de" if sum(w in _DE for w in words) / len(words) > 0.08 else "en"


TEXTS = {
    "en": {
        "opener": "Explain it to me like I've never seen it: what's the setup and what's the main idea?",
        "not_found": 'I can\'t find "{topic}" in the course material. Pick a topic from the list, or ask the tutor '
        "about it first.",
        "listen": "Go on, I'm listening. What's the main idea behind it?",
        "extend": "Okay, that holds together for me. Where else would the same idea show up?",
        "probe": 'Okay, I follow so far. How does "{point}" fit into what you just said?',
        "repair_1": 'Hm, I lose you a bit around "{point}". What happens there?',
        "repair_2": 'Which condition has to hold for "{point}" to work?',
        "repair_3": 'I think the slide "{heading}" says something about "{point}". How does that fit with your '
        "explanation?",
        "repair_4": "I think the course says it like this: {point}. Can you explain that part again in your own words?",
        "refer": 'I think this needs a first look at the slide "{heading}" before we go on. Open it, and let\'s '
        "continue afterwards.",
        "wrap_up": "Okay, I think I've got the main picture now. Let's wrap up.",
        "ended": "This session has ended. Start a new one whenever you like.",
        "reflect_gap": "Next time, could you explain this part in your own words: {gap}?",
        "reflect_transfer": "Where else in the course does the same idea show up?",
        "covered": "You explained",
    },
    "de": {
        "opener": "Erklär es mir, als hätte ich es noch nie gesehen: Worum geht es, und was ist die Grundidee?",
        "not_found": 'Ich finde "{topic}" nicht im Kursmaterial. Such dir ein Thema aus der Liste aus, oder frag '
        "zuerst den Tutor dazu.",
        "listen": "Erzähl weiter, ich höre zu. Was ist die Grundidee dahinter?",
        "extend": "Okay, das ergibt für mich Sinn. Wo würde dieselbe Idee noch auftauchen?",
        "probe": 'Okay, so weit komme ich mit. Wie passt "{point}" zu dem, was du gerade gesagt hast?',
        "repair_1": 'Hm, bei "{point}" verliere ich dich ein bisschen. Was passiert da?',
        "repair_2": 'Welche Bedingung muss gelten, damit "{point}" funktioniert?',
        "repair_3": 'Ich glaube, die Folie "{heading}" sagt etwas zu "{point}". Wie passt das zu deiner Erklärung?',
        "repair_4": "Ich glaube, im Kurs heißt es so: {point}. Kannst du den Teil noch mal in deinen Worten erklären?",
        "refer": 'Ich glaube, dafür brauchen wir zuerst einen Blick auf die Folie "{heading}". Öffne sie, und dann '
        "machen wir weiter.",
        "wrap_up": "Okay, ich glaube, jetzt habe ich das Gesamtbild. Lass uns zusammenfassen.",
        "ended": "Diese Session ist beendet. Starte gern eine neue.",
        "reflect_gap": "Kannst du beim nächsten Mal diesen Teil in deinen Worten erklären: {gap}?",
        "reflect_transfer": "Wo im Kurs taucht dieselbe Idee noch auf?",
        "covered": "Du hast erklärt",
    },
}


def text(lang: str, key: str, **kw) -> str:
    return TEXTS.get(lang, TEXTS["en"])[key].format(**kw)


# --- reply guardrails ------------------------------------------------------------------------

_PRAISE = re.compile(
    r"\b(great job|good job|well done|perfect|excellent|amazing|awesome|brilliant|you(?:'re| are) (?:really )?"
    r"(?:smart|clever|great)|super gemacht|perfekt|sehr gut gemacht|klasse|toll gemacht|genau so)\b[!.,]?",
    re.I,
)
_MARKDOWN = re.compile(r"(^\s*(?:[-*•]|\d+[.)]|#+)\s+)|[*_`#>]+", re.M)
_SENTENCES = re.compile(r"[^.!?]+[.!?]*")


_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|„[^“”]*[“”]")


def sentences(reply: str) -> list[str]:
    """Sentences of a reply; punctuation inside quotes (e.g. a quoted slide title) does not end a sentence."""
    quoted: list[str] = []

    def hide(m: re.Match) -> str:
        quoted.append(m.group(0))
        return f"\x00{len(quoted) - 1}\x00"

    def restore(part: str) -> str:
        return re.sub(r"\x00(\d+)\x00", lambda m: quoted[int(m.group(1))], part)

    masked = _QUOTED.sub(hide, reply)
    return [restore(s.strip()) for s in _SENTENCES.findall(masked) if s.strip()]


def question_count(reply: str) -> int:
    return sum(1 for s in sentences(reply) if s.endswith("?"))


async def _peer_voice(ctx: RunContext, out: PalReply) -> GuardrailResult:
    """Plain conversational text: no Markdown or lists, no emoji, at most four sentences."""
    cleaned = _MARKDOWN.sub("", out.spoken_reply)
    cleaned = re.sub(r"[\U0001F300-\U0001FAFF☀-➿]", "", cleaned)
    cleaned = " ".join(cleaned.split())
    parts = sentences(cleaned)
    if len(parts) > MAX_SENTENCES:  # keep the question, which comes last
        question = next((s for s in reversed(parts) if s.endswith("?")), None)
        kept = [s for s in parts if not s.endswith("?")][: MAX_SENTENCES - (1 if question else 0)]
        parts = [*kept, question] if question else kept
    fixed = " ".join(parts)
    if fixed == out.spoken_reply:
        return GuardrailResult(True, "peer voice")
    return GuardrailResult(False, "format repaired", out.model_copy(update={"spoken_reply": fixed}))


async def _no_generic_praise(ctx: RunContext, out: PalReply) -> GuardrailResult:
    fixed = " ".join(" ".join(_PRAISE.sub("", out.spoken_reply).split()).split())
    fixed = re.sub(r"^[,.!\s]+", "", fixed)
    if fixed == out.spoken_reply:
        return GuardrailResult(True, "no generic praise")
    return GuardrailResult(False, "generic praise removed", out.model_copy(update={"spoken_reply": fixed}))


async def _one_question(ctx: RunContext, out: PalReply) -> GuardrailResult:
    """Probe and repair turns ask exactly one question; other turns at most one."""
    parts = sentences(out.spoken_reply)
    questions = [i for i, s in enumerate(parts) if s.endswith("?")]
    needs_question = ctx.data.get("move", "probe").startswith(("probe", "repair"))
    if len(questions) == 1 or (not questions and not needs_question):
        return GuardrailResult(True, "one question")
    if questions:  # keep everything up to and including the first question
        fixed = " ".join(parts[: questions[0] + 1])
    else:
        fixed = f"{out.spoken_reply} {ctx.data['fallback_question']}".strip()
    return GuardrailResult(False, f"{len(questions)} questions -> 1", out.model_copy(update={"spoken_reply": fixed}))


async def _no_homework_result(ctx: RunContext, out: PalReply) -> GuardrailResult:
    """On a graded assignment, Study Pal talks about ideas only: no equations or numeric results."""
    if not ctx.data.get("homework"):
        return GuardrailResult(True, "no graded assignment involved")
    parts = [s for s in sentences(out.spoken_reply) if not re.search(r"=|\d+(?:[.,]\d+)?\s*(?:%|[a-zA-Z]{1,3}\b)?", s)]
    fixed = " ".join(parts) or ctx.data["fallback_question"]
    if fixed == out.spoken_reply:
        return GuardrailResult(True, "ideas only")
    return GuardrailResult(False, "results removed", out.model_copy(update={"spoken_reply": fixed}))


# --- analysis guardrail ------------------------------------------------------------------------


async def _grounded_analysis(ctx: RunContext, out: Analysis) -> GuardrailResult:
    """Every correct/unsound verdict cites a source the agent read; otherwise it becomes `uncertain`."""
    valid = {f"S{i}" for i in range(1, len(sources(ctx)) + 1)}
    claims, changed = [], 0
    for c in out.claims:
        found = [m.upper() for r in c.source_refs for m in re.findall(r"[Ss]\d+", r)]  # "[S1]", "S1, S2", "s1"
        refs = [r for r in dict.fromkeys(found) if r in valid]
        if c.status in ("correct", "unsound") and not refs:
            claims.append(c.model_copy(update={"status": "uncertain", "source_refs": []}))
            changed += 1
        else:
            claims.append(c.model_copy(update={"source_refs": refs}))
    update: dict = {"claims": claims}
    if out.verdict == "misconception" and not any(c.status == "unsound" for c in claims):
        update |= {"verdict": "uncertain", "suggested_move": "probe"}
        changed += 1
    if not changed:
        return GuardrailResult(True, "every assessment is grounded", out.model_copy(update=update))
    return GuardrailResult(False, f"{changed} ungrounded assessment(s) set to uncertain", out.model_copy(update=update))


ANALYST = AgentSpec(
    name="study_pal_analyst",
    title="Study Pal analysis",
    purpose="Silently checks a student's explanation against the course material.",
    system=(
        "You silently check a student's explanation of a course topic for Study Pal, a peer-explanation mode. "
        "Judge claims and reasoning only, against the course sources, and cite [S#] for every 'correct' or "
        "'unsound' status. Mark 'uncertain' or 'not_covered' instead of guessing; you are not a source of general "
        "knowledge. Harmless wording that does not change the meaning is a 'wording_issue', never a misconception. "
        "Never judge the person, their intelligence or exam readiness. Pick the single most foundational open "
        "point as highest_priority. suggested_move: 'listen' if the explanation is coherent and nothing important "
        "needs asking yet; 'probe' to test a missing essential or, when everything is sound, to extend it; "
        "'repair_N' (N = current repair level + 1, at most 4) only for a real gap, contradiction or misconception "
        "or when the student is stuck; 'refer_to_material' when the student has no picture of the topic at all; "
        "'wrap_up' when the essentials are articulated soundly."
    ),
    tools=[SEARCH_LECTURE],
    guardrails=[Guardrail("grounded_analysis", "Assessments cite course sources or are uncertain", _grounded_analysis)],
    max_steps=2,
    effort="medium",
)

MODE = chatbot.register(
    chatbot.Mode(
        name=MODE_NAME,
        label="Study Pal",
        description="You explain a topic you have already looked at; Study Pal asks one question at a time, like a "
        "curious friend in your study group, and shows you where your understanding has gaps.",
        role=(
            "You act as Study Pal, a curious fellow student in a study group. The student explains a university topic "
            "to you. You are not a teacher: never explain the topic yourself, never present it in your own words, "
            "never solve a derivation, and never hide the answer inside a question. You think clearly but have no "
            "special knowledge. Speak like a friend: relaxed, natural, curious, never condescending, theatrical or "
            "overly enthusiastic. Use one to three short sentences, at most four. No Markdown, lists, headings, "
            "citations or emoji. Ask exactly one question for a probe or repair move; a reaction plus one question "
            "is fine. Do not use technical terms the student has not introduced unless the course uses them."
        ),
        guardrails=[
            Guardrail("peer_voice", "Short plain conversational text", _peer_voice),
            Guardrail("no_generic_praise", "Praise only for something specific", _no_generic_praise),
            Guardrail("one_question", "Exactly one question in probe/repair turns", _one_question),
            Guardrail("no_homework_result", "Graded work: ideas only", _no_homework_result),
        ],
        max_steps=0,
        effort="low",
        setup=("topic", "depth"),
        options={
            "depths": [
                {"name": "rough", "label": "Rough"},
                {"name": "solid", "label": "Solid"},
                {"name": "almost_exam_ready", "label": "Almost exam-ready"},
            ]
        },
        placeholder="Explain it in your own words…",
    )
)
PAL = chatbot.spec(MODE)

MOVE_GUIDE = {
    "listen": "Briefly acknowledge and invite the student to go on. At most one open question.",
    "extend": "The explanation is sound. Confirm it briefly and specifically, then ask ONE extension question (an "
    "edge case, a consequence, a connection or a transfer) that follows directly from what the student just said.",
    "probe": "Ask ONE question that makes the student explain the priority point, without giving the answer away.",
    "repair_1": "Say where you lost the thread, without supplying the answer, ending in one question.",
    "repair_2": "Ask ONE narrow question about the assumption, variable, condition or link that needs checking.",
    "repair_3": "Give ONE minimal course-grounded cue or small analogy (no explanation, formula or conclusion), then "
    "ask the student to explain again.",
    "repair_4": "Name briefly and plainly what conflicts, then ask the student to explain it again in their own words.",
    "refer_to_material": "Say this needs a first look at the slide before you go on, and that you can continue "
    "afterwards. No question needed.",
    "wrap_up": "Say the main picture holds together for you and that you would wrap up. No question.",
}

# --- session state -----------------------------------------------------------------------------


async def _context(db: AsyncSession, course: Course, topic: str, document_id: int | None, page: int | None) -> dict:
    """Course context for a topic: top lecture sources, key points and whether a graded assignment is involved."""
    idf = await course_idf(db, course.id)
    all_hits = await retrieve(db, course.id, topic, k=6)
    homework = is_homework_question(topic, all_hits)
    hits = [h for h in relevant_hits(topic, all_hits, idf) if not h.is_homework and h.kind != "exam"][:3]
    if document_id and page:
        ctx = RunContext(db=db, course=course)
        current = await page_hit(ctx, document_id, page)
        if current:
            hits = [current, *[h for h in hits if h.chunk_id != current.chunk_id]][:3]
    if not hits:
        return {"found": False}
    topic_hit = best_topic_hit(hits) or hits[0]
    title_tokens = set(tokenize(course.title))
    points: list[str] = []
    for h in [topic_hit, *[x for x in hits if x is not topic_hit]]:
        for p in key_points(h.text):
            p = re.sub(r"^\[\d{1,2}:\d{2}\]\s*", "", p)  # recording timestamps
            tokens = set(tokenize(p))
            if p in points or (tokens and len(tokens & title_tokens) / len(tokens) >= 0.6):  # slide footers
                continue
            points.append(p)
    return {
        "found": True,
        "heading": topic_hit.heading or topic,
        "points": points[:6],
        "homework": homework,
        "hits": [
            h.source(f"S{i}")
            | {"text": h.text, "chunk_id": h.chunk_id, "title": h.document_title, "lecture_number": h.lecture_number}
            for i, h in enumerate(hits, 1)
        ],
    }


def _hits(setup: dict) -> list[Hit]:
    return [
        Hit(
            chunk_id=h["chunk_id"],
            document_id=h["document_id"],
            document_title=h["title"],
            kind=h["kind"],
            lecture_number=h["lecture_number"],
            page=h["page"],
            heading=h["heading"],
            text=h["text"],
            score=h["score"],
            is_homework=False,
        )
        for h in setup["hits"]
    ]


def public_sources(setup: dict) -> list[dict]:
    return [
        {
            "ref": h["ref"],
            "label": h["label"],
            "document_id": h["document_id"],
            "page": h["page"],
            "heading": h["heading"],
        }
        for h in setup.get("hits", [])
    ]


def source_hint(setup: dict) -> dict | None:
    first = setup.get("hits", [None])[0] if setup.get("hits") else None
    return {"label": first["label"], "document_id": first["document_id"], "page": first["page"]} if first else None


async def history(db: AsyncSession, course_id: int, user_id: int, session: str) -> list[TutorMessage]:
    """The latest Study Pal segment of a chat: from its setup message on, Study Pal messages only."""
    rows = (
        await db.scalars(
            select(TutorMessage)
            .where(
                TutorMessage.course_id == course_id,
                TutorMessage.user_id == user_id,
                TutorMessage.session == session,
                TutorMessage.mode == MODE_NAME,
            )
            .order_by(TutorMessage.id)
        )
    ).all()
    starts = [i for i, m in enumerate(rows) if m.role == "assistant" and "setup" in (m.meta or {})]
    if not starts:
        raise LookupError("no Study Pal session in this chat")
    return list(rows[starts[-1] :])


def _state(rows: list[TutorMessage]) -> dict:
    """The latest session state (the setup lives only in the first message)."""
    meta = next((m.meta for m in reversed(rows) if m.role == "assistant" and "state" in (m.meta or {})), {})
    return {k: v for k, v in meta.items() if k != "setup"}


def _add(db, course_id, user_id, session, role, content, meta=None, sources_=None) -> TutorMessage:
    msg = TutorMessage(
        course_id=course_id,
        user_id=user_id,
        session=session,
        mode=MODE_NAME,
        role=role,
        content=content,
        sources=sources_ or [],
        meta=meta or {},
    )
    db.add(msg)
    return msg


async def start(
    db: AsyncSession,
    course: Course,
    user_id: int,
    session: str,
    topic: str,
    depth: str,
    language: str = "en",
    document_id: int | None = None,
    page: int | None = None,
) -> TutorMessage:
    """Switch a chat to Study Pal: a new segment with the topic's course context and the opener."""
    lang = language if language in TEXTS else "en"
    ctx = await _context(db, course, topic, document_id, page)
    setup = {"topic": topic, "depth": depth, **ctx}
    if not ctx["found"]:
        meta = {"setup": setup, "state": "ended", "language": lang, "question_count": 0}
        msg = _add(db, course.id, user_id, session, "assistant", text(lang, "not_found", topic=topic), meta)
    else:
        meta = {
            "setup": setup,
            "state": "listen",
            "language": lang,
            "repair_level": 0,
            "stuck": 0,
            "turns": 0,
            "covered": [],
            "ledger": [],
            "ledger_correct": [],
            "open_gaps": [],
            "misconceptions": [],
            "analysis_run_ids": [],
            "question_count": 1,
            "source_hint": source_hint(setup),
        }
        msg = _add(db, course.id, user_id, session, "assistant", text(lang, "opener"), meta, public_sources(setup))
    await db.commit()
    return msg


# --- one turn ----------------------------------------------------------------------------------

_STUCK = re.compile(
    r"\b(i don'?t know|no idea|not sure|idk|i forgot|no clue|keine ahnung|weiß (ich )?nicht|weiss nicht|"
    r"keinen plan|vergessen)\b",
    re.I,
)
_NEVER_MET = re.compile(r"\b(never (heard|seen|learned)|haven'?t (learned|seen|had)|noch nie|nie gehört)\b", re.I)
_STOP = re.compile(
    r"^\s*(stop|end|that'?s all|i'?m done|let'?s stop|wrap up|fertig|ende|stopp|lass uns aufhören)\b", re.I
)


def _substantive(text_: str) -> bool:
    return len(re.findall(r"\w+", text_)) >= 6 and not _STUCK.search(text_)


def _offline_analysis(setup: dict, explanation: str, newest: str, prior: dict) -> Analysis:
    """Lexical fallback: which key points of the slides the student has explained so far."""
    points = setup["points"]
    tokens = set(tokenize(explanation))
    topic_words = set(tokenize(setup["topic"]))
    covered = [i for i, p in enumerate(points) if point_covered(p, tokens, topic_words)]
    missing = [p for i, p in enumerate(points) if i not in covered]
    student_sentences = [s for s in sentences(explanation) if len(s.split()) >= 4]

    def own_words(point: str) -> str:
        pt = set(tokenize(point))
        return max(student_sentences, key=lambda s: len(pt & set(tokenize(s))), default=point)

    claims = [
        Claim(
            student_claim=own_words(points[i]),
            status="correct",
            reason=f"Matches the slide: {points[i]}",
            source_refs=["S1"],
        )
        for i in covered
    ]
    level = prior.get("repair_level", 0)
    if _NEVER_MET.search(newest) and not covered:
        verdict, move = "not_covered", "refer_to_material"
    elif _STUCK.search(newest) or not _substantive(newest):
        verdict, move = "unclear", f"repair_{min(level + 1, REPAIR_MAX)}"
    elif not missing:
        verdict, move = "sound", "wrap_up" if prior.get("turns", 0) >= 1 else "probe"
    else:
        newly = len(covered) > len(prior.get("covered", []))
        verdict = "partly_sound" if covered else "unclear"
        move = "probe" if newly or not covered else f"repair_{min(level + 1, REPAIR_MAX)}"
    return Analysis(
        verdict=verdict,
        claims=claims,
        reasoning_links=[],
        missing_essentials=missing,
        highest_priority=missing[0] if missing else "",
        suggested_move=move,
        confidence="low",
    )


def _decide(analysis: Analysis, prior: dict, newest: str) -> tuple[str, int]:
    """Turn policy: clamp the suggested move to the ladder (at most one level up per turn)."""
    level = prior.get("repair_level", 0)
    move = analysis.suggested_move
    if prior.get("turns", 0) + 1 >= MAX_TURNS:
        return "wrap_up", level
    if move == "refer_to_material" or (level >= REPAIR_MAX and analysis.verdict in ("unclear", "misconception")):
        return "refer_to_material", level
    if move.startswith("repair") or analysis.verdict == "misconception" or _STUCK.search(newest):
        level = min(level + 1, REPAIR_MAX)
        return f"repair_{level}", level
    if move == "wrap_up" and prior.get("turns", 0) + 1 < MIN_TURNS_BEFORE_WRAP_UP:
        move = "probe"  # one sound explanation is not enough: test it once with an extension first
    if analysis.verdict == "sound" and move in ("probe", "listen"):
        return "extend", 0
    return move, 0 if analysis.verdict in ("sound", "partly_sound") else level


def _offline_reply(lang: str, move: str, point: str, heading: str) -> str:
    key = {
        "extend": "extend",
        "probe": "probe",
        "listen": "listen",
        "refer_to_material": "refer",
        "wrap_up": "wrap_up",
    }.get(move, move)
    concept = point.split(":")[0].split("–")[0].strip()[:80] or heading
    return text(lang, key, point=point if move == "repair_4" else concept, heading=heading)


async def reply(db: AsyncSession, course: Course, user_id: int, session: str, student_text: str) -> TutorMessage:
    rows = await history(db, course.id, user_id, session)
    prior = _state(rows)
    setup = rows[0].meta["setup"]
    if prior.get("state") == "ended":
        raise PermissionError("session ended")
    lang = detect_language(student_text, prior.get("language", "en"))
    question = _add(db, course.id, user_id, session, "user", student_text)
    await db.flush()  # the question's id lets the chat offer "edit" at once

    if _STOP.search(student_text):
        msg = _add(
            db,
            course.id,
            user_id,
            session,
            "assistant",
            text(lang, "wrap_up"),
            {
                **prior,
                "state": "wrap_up",
                "language": lang,
                "question_count": 0,
                "move": "wrap_up",
                "question_id": question.id,
            },
        )
        await db.commit()
        return msg

    explanation = " ".join([m.content for m in rows if m.role == "user"] + [student_text])
    ctx = RunContext(db=db, course=course, user_id=user_id)
    register(ctx, _hits(setup))
    ctx.data["homework"] = setup.get("homework", False)
    convo = "\n".join(f"{'student' if m.role == 'user' else 'study_pal'}: {m.content}" for m in rows[-8:])
    gaps = "; ".join(prior.get("open_gaps", [])) or "none yet"

    found = await harness.run(
        ANALYST,
        ctx,
        task="analyse_study_pal_explanation",
        output=Analysis,
        prompt=(
            f"TOPIC: {setup['topic']}\nSELF-REPORTED DEPTH: {setup['depth']}\n"
            f"CURRENT REPAIR LEVEL: {prior.get('repair_level', 0)}\nOPEN GAPS SO FAR: {gaps}\n"
            + ("GRADED ASSIGNMENT INVOLVED: discuss ideas only, never results.\n" if setup.get("homework") else "")
            + "KEY COURSE POINTS:\n"
            + "\n".join(f"- {p}" for p in setup["points"])
            + f"\n\nCOURSE SOURCES:\n{source_block([(f'S{i}', h) for i, h in enumerate(sources(ctx), 1)])}"
            f"\n\nCONVERSATION SO FAR:\n{convo}\n\nNEWEST STUDENT TURN:\n{student_text}"
        ),
        offline=lambda c: _async(_offline_analysis(setup, explanation, student_text, prior)),
        summary=setup["topic"],
    )
    analysis: Analysis = found.output
    move, level = _decide(analysis, prior, student_text)
    point = analysis.highest_priority or (analysis.missing_essentials or [setup["heading"]])[0]
    fallback = _offline_reply(
        lang, move if move.startswith(("probe", "repair", "extend")) else "probe", point, setup["heading"]
    )

    ctx.data.update(move=move if move != "extend" else "probe", fallback_question=fallback)
    spoken = await harness.run(
        PAL,
        ctx,
        task="study_pal_turn",
        output=PalReply,
        prompt=(
            f"LANGUAGE OF THE STUDENT: {'German' if lang == 'de' else 'English (or the language the student uses)'}\n"
            f"TOPIC: {setup['topic']}\nMOVE: {move}\nHOW: {MOVE_GUIDE.get(move, MOVE_GUIDE['probe'])}\n"
            f'PRIVATE (never mention it): the point to work on is "{point}"; verdict {analysis.verdict}.\n'
            + (
                f"COURSE CUE YOU MAY USE (level 3 only, briefly): {setup['points'][0] if setup['points'] else ''}\n"
                if move == "repair_3"
                else ""
            )
            + f"\nCONVERSATION:\n{convo}\nstudent: {student_text}\n\nWrite Study Pal's reply."
        ),
        offline=lambda c: _async(PalReply(spoken_reply=_offline_reply(lang, move, point, setup["heading"]))),
        summary=move,
    )
    reply_text = spoken.output.spoken_reply

    ledger = {c["student_claim"]: c for c in prior.get("ledger", [])}
    for c in analysis.claims:
        ledger[c.student_claim] = c.model_dump()
    misconceptions = [c for c in ledger.values() if c["status"] == "unsound" and c["source_refs"]]
    if analysis.verdict == "sound":
        misconceptions = []
    offline_covered = [
        i
        for i, p in enumerate(setup["points"])
        if point_covered(p, set(tokenize(explanation)), set(tokenize(setup["topic"])))
    ]
    state = {"refer_to_material": "probe", "wrap_up": "wrap_up"}.get(
        move, "repair" if move.startswith("repair") else "probe" if move != "listen" else "listen"
    )
    meta = {
        **prior,
        "state": state,
        "language": lang,
        "move": move,
        "verdict": analysis.verdict,
        "confidence": analysis.confidence,
        "repair_level": level,
        "stuck": prior.get("stuck", 0) + 1 if analysis.verdict in ("unclear", "misconception") else 0,
        "turns": prior.get("turns", 0) + (1 if _substantive(student_text) else 0),
        "covered": offline_covered,
        "ledger": list(ledger.values()),
        "ledger_correct": [c["student_claim"] for c in ledger.values() if c["status"] == "correct"],
        "open_gaps": analysis.missing_essentials[:4],
        "misconceptions": misconceptions[:4],
        "analysis_run_ids": [*prior.get("analysis_run_ids", []), found.run_id],
        "question_count": question_count(reply_text),
        "source_hint": source_hint(setup) if move in ("repair_3", "repair_4", "refer_to_material") else None,
        "engine": spoken.engine,
        "analysis_engine": found.engine,
        "question_id": question.id,
    }
    msg = _add(db, course.id, user_id, session, "assistant", reply_text, meta)
    await db.commit()
    return msg


async def _async(value):
    return value


# --- wrap-up -------------------------------------------------------------------------------------


async def end(db: AsyncSession, course: Course, user_id: int, session: str) -> TutorMessage:
    """End the Study Pal segment: a truthful summary message, then the private learning signals. Idempotent."""
    rows = await history(db, course.id, user_id, session)
    prior = _state(rows)
    if prior.get("state") == "ended":
        done = next((m for m in reversed(rows) if (m.meta or {}).get("summary")), None)
        if done:
            return done
    setup = rows[0].meta["setup"]
    lang = prior.get("language", "en")
    if not setup.get("found"):
        summary = {
            "topic": setup["topic"],
            "key_epiphanies": [],
            "remaining_gaps": [],
            "reflection_question": "",
            "course_sources": [],
            "summary_confidence": "uncertain",
        }
        msg = _add(
            db,
            course.id,
            user_id,
            session,
            "assistant",
            text(lang, "wrap_up"),
            {**prior, "state": "ended", "summary": summary, "question_count": 0},
        )
        await db.commit()
        return msg
    ledger = prior.get("ledger", [])
    epiphanies: list[str] = []
    for c in ledger:
        claim = " ".join(c["student_claim"].split())
        tokens = set(tokenize(claim))
        duplicate = any(
            len(tokens & set(tokenize(e))) / max(1, min(len(tokens), len(set(tokenize(e))))) > 0.6 for e in epiphanies
        )
        if c["status"] == "correct" and not duplicate:
            epiphanies.append(claim)
    gaps = [*prior.get("open_gaps", []), *[m["reason"] for m in prior.get("misconceptions", [])]]
    hint = source_hint(setup)
    remaining = [{"text": g, "source": hint} for g in dict.fromkeys(gaps)][:4]
    turns = prior.get("turns", 0)
    reflection = (
        (text(lang, "reflect_gap", gap=_short(remaining[0]["text"])) if remaining else text(lang, "reflect_transfer"))
        if turns
        else ""
    )
    engines = {prior.get("analysis_engine")}
    confidence = (
        "uncertain"
        if not turns
        else "grounded"
        if engines == {"llm"} and prior.get("confidence") != "low"
        else "partial"
    )
    summary = {
        "topic": setup["topic"],
        "key_epiphanies": epiphanies[:5],
        "remaining_gaps": remaining,
        "reflection_question": reflection,
        "course_sources": public_sources(setup),
        "summary_confidence": confidence,
    }

    if turns >= 2:  # only a meaningful attempt updates the student's private focus record
        refs = [{"document_id": h["document_id"], "page": h["page"]} for h in setup["hits"][:1]]
        topic = setup["heading"]
        for m in prior.get("misconceptions", [])[:2]:
            await analyst.record(
                db,
                user_id=user_id,
                course_id=course.id,
                topic=topic,
                kind="misconception",
                description=f"Study Pal: {m['reason'][:200]}",
                source="study_pal",
                evidence=f"Study Pal session on {setup['topic']}",
                refs=refs,
            )
        if prior.get("open_gaps") and not epiphanies:
            await analyst.record(
                db,
                user_id=user_id,
                course_id=course.id,
                topic=topic,
                kind="gap",
                description=f"Study Pal: could not yet explain {prior['open_gaps'][0][:160]}",
                source="study_pal",
                evidence=f"Study Pal session on {setup['topic']}",
                refs=refs,
            )

    msg = _add(
        db,
        course.id,
        user_id,
        session,
        "assistant",
        text(lang, "wrap_up"),
        {**prior, "state": "ended", "summary": summary, "question_count": 0},
        public_sources(setup),
    )
    await db.commit()
    return msg


def _short(gap: str, limit: int = 90) -> str:
    gap = gap.strip().rstrip(".")
    return gap if len(gap) <= limit else gap[:limit].rsplit(" ", 1)[0] + "…"
