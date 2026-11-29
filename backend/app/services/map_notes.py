"""The tutor chat feeds the knowledge map.

After a tutor turn the analysing agent asks: did this exchange show something the student does not understand?
If so it files the gap on the map: on the node that already covers it, or on a new proposed node
(`concept_growth.propose`, hidden from everyone else until staff confirm it). The tutor's reply gets a note
(`meta.map_note`), which the chat shows as "I think the real problem is … I put it on your map under …" with
two buttons. "That's right" keeps the entry, "Not really" takes it back (`decide`).

With a model the analysis runs after the answer was sent and reaches the chat over the WebSocket
(`tutor.map_note`); offline it runs inline on a strict heuristic (explicit confusion + a matching node).
"""

import asyncio
import logging
import re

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


class NewNode(BaseModel):
    # no length limits here: strict structured output drops them, so a long answer must not fail validation
    title: str = Field(description="Short name of the missing skill, at most 8 words")
    description: str = Field(description="What the skill is, one or two sentences")
    parent: str = Field(description="key of the existing map node this skill belongs under")
    reason: str = Field(description="Why the parent needs this skill, one sentence")
    typical_mistake: str = Field(default="", description="The mistake that reveals the gap, one sentence")
    check_question: str = Field(default="", description="One short question that shows whether the student has it now")
    check_answer: str = Field(default="", description="The model answer to the check question, one or two sentences")


class Placement(BaseModel):
    is_gap: bool = Field(description="True only if the exchange reveals something the student does not understand")
    kind: str = Field(default="gap", description="gap (something is missing) or misconception (believed wrongly)")
    statement: str = Field(default="", description="One sentence to the student: what you think the real problem is")
    node_key: str = Field(default="", description="key of the map node that covers the root cause, or empty")
    new_node: NewNode | None = Field(default=None, description="Only when no existing node covers the root cause")
    confidence: float = Field(default=0.0, description="0 to 1")


SYSTEM = (
    "You are the analysing agent of a university course. You read one exchange between a student and the AI tutor "
    "and decide whether it reveals something specific the student does not understand.\n"
    "- A plain question out of curiosity is NOT a gap. A gap shows when the student states something wrong, mixes "
    "up concepts, asks again about the same thing, or says they do not understand.\n"
    "- Find the ROOT cause: the most basic skill that is missing, not the surface topic. A student can fail a "
    "cycle balance because they cannot multiply two fractions; then the gap is multiplying fractions.\n"
    "- Place it on the KNOWLEDGE MAP: pick the deepest existing node that covers the root cause (node_key). "
    "Nodes marked 'proposed' were added for other students and count as existing. Only if no node covers it, "
    "describe new_node under the closest existing parent (parent = that node's key).\n"
    "- statement: one sentence to the student in second person, in the language given as STATEMENT LANGUAGE, "
    "naming what you think the real problem is. No blame.\n"
    "- confidence: how sure you are that this is a real gap of this student (0-1). Be conservative."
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
        signal = any(re.search(s, question, re.I) for m in n.misconceptions or [] for s in m.get("signals", []))
        score += 1.0 if signal else 0.0
        score += {"atom": 0.02, "concept": 0.01}.get(n.kind, 0)  # on a tie the more specific node
        if score > best_score:
            best, best_score, best_signal = n, score, signal
    # naming a topic is not a gap: the student must say they are stuck, or show the node's typical mistake
    if best is None or best_score < 0.6 or not (STUCK.search(question) or best_signal):
        return Placement(is_gap=False)
    return Placement(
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
    """File the gap on the map and attach the note to the tutor's reply. Returns the note, or None."""
    if not p.is_gap or p.confidence < cm.MIN_CONFIDENCE:
        return None
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    node = next((n for n in nodes.values() if n.key == p.node_key), None) if p.node_key else None
    outcome = "existing"
    if node is None and p.new_node is not None:
        nn = p.new_node
        try:
            node, outcome = await concept_growth.propose(
                db,
                course,
                title=nn.title.strip()[:120],
                description=nn.description.strip()[:600],
                parent=nn.parent,
                reason=nn.reason.strip()[:300] or "Needed for this topic.",
                typical_mistake=nn.typical_mistake.strip()[:300],
                check={"question": nn.check_question.strip(), "answer": nn.check_answer.strip(), "accept": []}
                if nn.check_question.strip() and nn.check_answer.strip()
                else None,
            )
        except (LookupError, ValueError) as exc:
            log.info("map note not placed: %s", exc)
            return None
        g = await cm.graph(db, course.id)
        # while the lecturer reviews a draft, nothing is filed on draft nodes or below them: students cannot see them
        if node.id not in _usable(g) or any(p not in _usable(g) for p in g.parents[node.id]):
            if outcome == "created":
                await db.delete(node)
            log.info("map note not placed: the matching node is still an unpublished draft")
            return None
    if node is None:
        return None
    row = await db.scalar(select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == node.id))
    before = row.state if row else None
    await cm.set_state(db, course.id, user_id, node.id, "gap", source="tutor chat", text=question)
    note = {
        "node_id": node.id,
        "title": node.title,
        "kind": node.kind,
        "path": [{"id": i, "title": g.nodes[i].title} for i in g.path_to_root(node.id)],
        "proposed": node.status == "proposed",
        "created": outcome == "created",
        "counted": outcome in ("created", "evidence"),  # this note raised the proposal's evidence count
        "statement": p.statement.strip()[:400] or f"“{node.title}” does not seem solid yet.",
        "known": before == "gap",
        "before": before,
        "status": "pending",
    }
    message.meta = {**(message.meta or {}), "map_note": note, "map_note_pending": False}
    return note


async def analyse_reply(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, question: str, history: list
) -> dict | None:
    try:
        p = await detect(db, course, question, message.content, history)
        note = await place(db, course, user_id, message, p, question) if p else None
    except Exception:  # the map note must never break the chat
        log.exception("map note failed")
        note = None
    if note is None and (message.meta or {}).get("map_note_pending"):
        message.meta = {**message.meta, "map_note_pending": False}
    return note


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
            note = await analyse_reply(session, c, user_id, row, question, history)
            await session.commit()
        await hub.broadcast(course_id, "tutor.map_note", {"message_id": message_id, "note": note}, user_id=user_id)

    asyncio.get_running_loop().create_task(job())


async def decide(db: AsyncSession, course: Course, user_id: int, message: TutorMessage, verdict: str) -> dict:
    """The student's answer to the note: 'right' keeps the gap, 'wrong' takes the entry back."""
    note = (message.meta or {}).get("map_note")
    if not note:
        raise LookupError("this answer has no map note")
    if note["status"] != "pending":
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
