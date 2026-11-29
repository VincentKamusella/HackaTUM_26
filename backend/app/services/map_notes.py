"""The tutor chat feeds the knowledge map.

After a tutor turn the analysing agent asks: did this exchange show something the student does not understand?
If so it attaches a note to the tutor's reply (`meta.map_note`): "I think the real problem is …, on your map
under …", with two buttons. Nothing is written yet: the note is a hypothesis. Only "That's right" (`decide`)
files the gap: on the node that already covers it, or on a new proposed node (`concept_growth.propose`, hidden
from everyone else until staff confirm it). "Not really" just closes the note. So an unconfirmed guess never
changes the student's map, the staff numbers or the proposals staff review.

With a model the analysis runs after the answer was sent and reaches the chat over the WebSocket
(`tutor.map_note`); offline it runs inline on a strict heuristic (explicit confusion + a matching node).
"""

import asyncio
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import hub
from app.models import ConceptNode, ConceptState, Course, TutorMessage
from app.services import concept_growth, llm
from app.services import concept_map as cm

log = logging.getLogger(__name__)

# offline: only an explicit statement of not understanding counts, a plain "how does X work?" does not
STUCK = re.compile(
    r"\b(don'?t (get|understand)|do not (get|understand)|not sure (how|why|what)|confus\w*|stuck|lost|unclear|"
    r"i thought|keep getting|always get|still wrong|makes no sense|verstehe .* nicht|check\w* .* nicht)\b",
    re.I,
)


# A question about a topic is not a claim: typical-mistake patterns only count when the student states something.
QUESTION = re.compile(
    r"\?\s*$|^\s*(why|how|what|when|which|where|is|are|does|do|can|could|warum|wie|was|wann|ist|kann)\b", re.I
)


class NewNode(BaseModel):
    # no length limits here: strict structured output drops them, so a long answer must not fail validation
    title: str = Field(description="Short name of the missing skill, at most 8 words")
    description: str = Field(description="What the skill is, one or two sentences")
    parent: str = Field(description="key of the existing map node this skill belongs under")
    reason: str = Field(description="Why the parent needs this skill, one sentence")
    typical_mistake: str = Field(default="", description="The mistake that reveals the gap, one sentence")
    check_question: str = Field(default="", description="One short question that shows whether the student has it now")
    check_answer: str = Field(default="", description="The model answer to the check question, one or two sentences")


SIGNALS = ("none", "stated_confusion", "wrong_claim", "contradiction", "asked_again_after_explanation")


class Placement(BaseModel):
    signal: Literal["none", "stated_confusion", "wrong_claim", "contradiction", "asked_again_after_explanation"] = (
        Field(default="none", description="Which kind of evidence the student's own words give")
    )
    is_gap: bool = Field(description="True only if `signal` is not none and shows something not understood")
    kind: str = Field(default="gap", description="gap (something is missing) or misconception (believed wrongly)")
    statement: str = Field(default="", description="One sentence to the student: what you think the real problem is")
    node_key: str = Field(default="", description="key of the map node that covers the root cause, or empty")
    new_node: NewNode | None = Field(default=None, description="Only when no existing node covers the root cause")
    confidence: float = Field(default=0.0, description="0 to 1")
    check_question: str = Field(
        default="",
        description="Only if is_gap: ONE short question that shows whether the student has the root cause now",
    )
    check_answer: str = Field(default="", description="The model answer to check_question, one or two sentences")


SYSTEM = (
    "You are the analysing agent of a university course. You read one exchange between a student and the AI tutor "
    "and decide whether it reveals something specific the student does not understand.\n"
    "- A plain question out of curiosity is NOT a gap (signal none): asking how, why or when something works, or "
    "for an example, is normal learning. Harmless imprecise wording is not a gap either.\n"
    "- signal: stated_confusion (they say they do not understand or are stuck), wrong_claim (they state something "
    "wrong for this course), contradiction, asked_again_after_explanation (the same point again after the tutor "
    "explained it in this chat). Only then is_gap may be true.\n"
    "- Find the ROOT cause: the most basic skill that is missing, not the surface topic. A student can fail a "
    "cycle balance because they cannot multiply two fractions; then the gap is multiplying fractions.\n"
    "- Place it on the KNOWLEDGE MAP: pick the deepest existing node that covers the root cause (node_key). "
    "Nodes marked 'proposed' were added for other students and count as existing. Only if no node covers it, "
    "describe new_node under the closest existing parent (parent = that node's key).\n"
    "- statement: one sentence to the student in second person, in the language given as STATEMENT LANGUAGE, "
    "naming what you think the real problem is. No blame.\n"
    "- confidence: how sure you are that this is a real gap of this student (0-1). Be conservative.\n"
    "- check_question (only if is_gap): ONE short question, answerable in one or two sentences or a number, that "
    "tests the ROOT cause without giving the answer away. For a wrong_claim, put the student's own belief to "
    "the test on a tiny concrete case from the course. For confusion, ask them to explain the missing step in "
    "one sentence. Use the course's notation, in the STATEMENT LANGUAGE. check_answer: the model answer."
)


GERMAN = re.compile(r"\b(ich|nicht|und|ist|das|die|der|warum|wieso|wie|verstehe|aufgabe|habe|kann|bei|eine?)\b", re.I)


def _language(text: str) -> str:
    """The app is English; a clearly German message gets a German statement."""
    return "German" if len(GERMAN.findall(text)) >= 3 else "English"


def _usable(g: cm.Graph) -> dict[int, ConceptNode]:
    """Nodes a gap may be filed on: the published map plus proposals that grew out of other students' mistakes."""
    return {i: n for i, n in g.nodes.items() if (n.status == "confirmed" and n.approved) or n.status == "proposed"}


def _map_lines(g: cm.Graph, nodes: dict[int, ConceptNode]) -> str:
    lines = []
    for i, n in nodes.items():
        under = ", ".join(g.nodes[p].title for p in g.parents[i] if p in nodes) or "-"
        tag = " (proposed)" if n.status == "proposed" else ""
        lines.append(f"{n.key} | {n.kind}{tag} | {n.title} | under: {under}")
    return "\n".join(lines)


def offline_placement(g: cm.Graph, question: str) -> Placement:
    """No model: the student says they are stuck and the question names a node (or shows its typical mistake)."""
    nodes = _usable(g)
    words = cm._stems(question)
    best, best_score, best_signal = None, 0.0, False
    for n in nodes.values():
        title = cm._stems(n.title)
        hit = cm._overlap(title, words)
        score = hit / len(title) if title and hit else 0.0
        signal = not QUESTION.search(question) and any(
            re.search(s, question, re.I) for m in n.misconceptions or [] for s in m.get("signals", [])
        )
        score += 1.0 if signal else 0.0
        score += {"atom": 0.02, "concept": 0.01}.get(n.kind, 0)  # on a tie the more specific node
        if score > best_score:
            best, best_score, best_signal = n, score, signal
    # naming a topic is not a gap: the student must say they are stuck, or show the node's typical mistake
    if best is None or best_score < 0.6 or not (STUCK.search(question) or best_signal):
        return Placement(is_gap=False)
    return Placement(
        signal="stated_confusion" if STUCK.search(question) else "wrong_claim",
        is_gap=True,
        statement=f"Your question suggests that “{best.title}” is not solid yet.",
        node_key=best.key,
        confidence=0.7,
    )


async def detect(
    db: AsyncSession, course: Course, question: str, answer: str, history: list[tuple[str, str]]
) -> Placement | None:
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    if not nodes:
        return None
    if not llm.enabled():
        return offline_placement(g, question)
    convo = "\n".join(f"{role}: {text[:600]}" for role, text in (history or [])[-6:])
    prompt = (
        f"COURSE: {course.title}\n\nKNOWLEDGE MAP (key | kind | title | under):\n{_map_lines(g, nodes)}\n\n"
        + (f"EARLIER IN THIS CHAT:\n{convo}\n\n" if convo else "")
        + f"STUDENT: {question[:2000]}\n\nTUTOR ANSWERED: {answer[:2500]}\n\n"
        f"STATEMENT LANGUAGE: {_language(question)}"
    )
    return await llm.structured(SYSTEM, prompt, Placement, role="analyst", effort="low", max_tokens=1500)


async def place(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, p: Placement, question: str
) -> dict | None:
    """Attach the hypothesis to the tutor's reply as a pending note. Writes nothing to the map (see `decide`)."""
    if not p.is_gap or p.signal == "none" or p.confidence < cm.MIN_CONFIDENCE:
        return None  # no evidence in the student's own words: curiosity, not a gap
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    node = next((n for n in nodes.values() if n.key == p.node_key), None) if p.node_key else None
    new_node, parent = None, None
    if node is None and p.new_node is not None:
        nn = p.new_node
        match, score = concept_growth.best_match(g, nn.title, nn.description)
        if match and (
            score >= concept_growth.DUPLICATE
            or concept_growth._title_sim(nn.title, match.title) >= concept_growth.TITLE_DUPLICATE
        ):
            node = match  # an existing (or already proposed) node covers it
        else:
            parent = concept_growth.resolve_parent(g, nn.parent)
            if parent is None or len(g.path_to_root(parent.id)) >= cm.MAX_DEPTH or not nn.reason.strip():
                log.info("map note not placed: no valid parent for the proposed skill %r", nn.title)
                return None
            new_node = nn.model_dump()
    # while the lecturer reviews a draft, nothing is filed on draft nodes or below them: students cannot see them
    anchor = node or parent
    if anchor is None or anchor.id not in nodes or any(i not in nodes for i in g.path_to_root(anchor.id)):
        log.info("map note not placed: no published node for it")
        return None
    row = await db.scalar(
        select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == anchor.id)
    )
    before = row.state if (row and node is not None) else None
    path = [{"id": i, "title": g.nodes[i].title} for i in g.path_to_root(anchor.id)]
    if new_node:
        path.append({"id": None, "title": new_node["title"].strip()[:120]})
    note = {
        "node_id": node.id if node else None,
        "title": node.title if node else new_node["title"].strip()[:120],
        "kind": node.kind if node else "atom",
        "path": path,
        "proposed": bool(new_node) or node.status == "proposed",
        "created": bool(new_node),  # confirming creates a proposed node for it
        "new_node": new_node,
        "counted": False,
        "statement": p.statement.strip()[:400]
        or f"“{(node.title if node else new_node['title'])}” does not seem solid yet.",
        "question": question[:300],
        "known": before == "gap",
        "before": before,
        "status": "pending",
    }
    message.meta = {**(message.meta or {}), "map_note": note, "map_note_pending": False}
    return note


async def analyse_reply(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, question: str, history: list
) -> dict:
    """Gap triage for one tutor answer (gap_checks): a suspicion gets a check question, a second signal files it."""
    from app.services import gap_checks  # gap_checks builds on this module

    try:
        result = await gap_checks.triage(db, course, user_id, message, question, history)
    except Exception:  # the analysis must never break the chat
        log.exception("gap triage failed")
        result = {}
    if (message.meta or {}).get("map_note_pending"):
        message.meta = {**message.meta, "map_note_pending": False}
    return result


async def after_reply(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, question: str, history: list
) -> None:
    """Called once the tutor's reply exists (the caller commits). Offline inline, with a model in the background."""
    meta = message.meta or {}
    if meta.get("homework_mode"):  # graded work: the tutor only hints, and nothing is filed
        return
    if not llm.enabled():
        await analyse_reply(db, course, user_id, message, question, history)
        return
    message.meta = {**meta, "map_note_pending": True}
    message_id, course_id = message.id, course.id

    async def job() -> None:
        from app.database.connection import SessionLocal

        await asyncio.sleep(0.4)  # let the request commit the reply first
        async with SessionLocal() as session:
            row = None
            for _ in range(10):
                # locked: the background answer check may update the same message
                row = await session.get(TutorMessage, message_id, with_for_update=True)
                if row is not None:
                    break
                await asyncio.sleep(0.5)
            if row is None:  # the reply was regenerated or deleted meanwhile
                return
            c = await session.get(Course, course_id)
            result = await analyse_reply(session, c, user_id, row, question, history)
            await session.commit()
        await hub.broadcast(
            course_id,
            "tutor.map_note",
            {"message_id": message_id, "note": result.get("note"), "check": result.get("check")},
            user_id=user_id,
        )

    asyncio.get_running_loop().create_task(job())


async def file_gap(db: AsyncSession, course: Course, user_id: int, note: dict) -> dict:
    """A confirmed hypothesis becomes a gap on the student's map (creating or counting a proposed node)."""
    node, counted = None, False
    if note.get("new_node"):
        nn = note["new_node"]
        node, outcome = await concept_growth.propose(
            db,
            course,
            title=nn["title"].strip()[:120],
            description=nn["description"].strip()[:600],
            parent=nn["parent"],
            reason=nn["reason"].strip()[:300] or "Needed for this topic.",
            typical_mistake=nn.get("typical_mistake", "").strip()[:300],
            check={"question": nn["check_question"].strip(), "answer": nn["check_answer"].strip(), "accept": []}
            if nn.get("check_question", "").strip() and nn.get("check_answer", "").strip()
            else None,
        )
        counted = outcome in ("created", "evidence")
    else:
        node = await db.get(ConceptNode, note["node_id"])
        if node is None:
            raise LookupError("the map node of this note no longer exists")
        if node.status == "proposed":  # one more student confirmed running into it
            node.evidence_count += 1
            counted = True
    await cm.set_state(db, course.id, user_id, node.id, "gap", source="tutor chat", text=note.get("question", ""))
    row = await db.scalar(
        select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == node.id)
    )
    if row is not None and row.evidence:
        row.evidence = [*row.evidence[:-1], {**row.evidence[-1], "confirmed": True}]
    g = await cm.graph(db, course.id)
    note = {
        **note,
        "status": "confirmed",
        "node_id": node.id,
        "path": [{"id": i, "title": g.nodes[i].title} for i in g.path_to_root(node.id)]
        if node.id in g.nodes
        else note["path"],
        "counted": counted,
        "new_node": None,
    }
    return note


async def decide(db: AsyncSession, course: Course, user_id: int, message: TutorMessage, verdict: str) -> dict:
    """The student's answer to the note. 'right' files the gap (and the proposed node); 'wrong' just closes it."""
    note = (message.meta or {}).get("map_note")
    if not note:
        raise LookupError("this answer has no map note")
    if note["status"] != "pending":
        return note
    if verdict != "right":
        note = {**note, "status": "rejected"}  # nothing was written, so nothing has to be undone
    else:
        note = await file_gap(db, course, user_id, note)
    message.meta = {**message.meta, "map_note": note}
    await db.commit()
    return note
    node = await db.get(ConceptNode, note["node_id"])
    row = await db.scalar(
        select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == note["node_id"])
    )
    if verdict == "right":
        note = {**note, "status": "confirmed"}
        if row is not None:
            row.evidence = [*row.evidence[:-1], {**row.evidence[-1], "confirmed": True}] if row.evidence else []
    else:
        note = {**note, "status": "rejected"}
        if row is not None:
            evidence = list(row.evidence)
            for i in range(len(evidence) - 1, -1, -1):  # drop the entry this note added
                if evidence[i].get("source") == "tutor chat":
                    del evidence[i]
                    break
            row.evidence = evidence
            if note.get("before") != "gap":  # an older gap (e.g. from an upload) stays
                if note.get("before") is None and not row.self_rating and not row.reflection:
                    await db.delete(row)
                else:
                    row.state = note.get("before") or "unknown"
        if node is not None and node.status == "proposed" and note.get("counted"):
            node.evidence_count = max(0, node.evidence_count - 1)
            if node.evidence_count == 0:  # nobody else ran into it: the proposal goes away
                node.status = "rejected"
    message.meta = {**message.meta, "map_note": note}
    await db.commit()
    return note
