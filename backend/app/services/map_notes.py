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


# offline: "I can't do X" states a missing skill outright (filed at once); "I don't understand X" gets a check first
CANT = re.compile(
    r"\b(can'?t|cannot|unable to|no idea how|kann (ich )?(\w+ ){0,4}nicht|keine ahnung( wie)?|krieg\w* .* nicht hin)\b",
    re.I,
)


# A question about a topic is not a claim: typical-mistake patterns only count when the student states something.
QUESTION = re.compile(
    r"\?\s*$|^\s*(why|how|what|when|which|where|is|are|does|do|can|could|warum|wie|was|wann|ist|kann)\b", re.I
)


class NewNode(BaseModel):
    # no length limits here: strict structured output drops them, so a long answer must not fail validation
    title: str = Field(
        description="Short name of the missing skill, at most 8 words, in the language of the map's node titles "
        "(not the student's language)"
    )
    description: str = Field(description="What the skill is, one or two sentences, in the language of the map")
    parent: str = Field(
        description="key of the existing map node that really needs this skill, or 'foundations' if no node of "
        "this course needs it (e.g. vectors in a course without vectors)"
    )
    reason: str = Field(description="Why the parent needs this skill, one sentence")
    typical_mistake: str = Field(default="", description="The mistake that reveals the gap, one sentence")
    check_question: str = Field(default="", description="One short question that shows whether the student has it now")
    check_answer: str = Field(default="", description="The model answer to the check question, one or two sentences")


SIGNALS = ("none", "stated_confusion", "wrong_claim", "wrong_work", "contradiction", "asked_again_after_explanation")


class Placement(BaseModel):
    signal: Literal[
        "none", "stated_confusion", "wrong_claim", "wrong_work", "contradiction", "asked_again_after_explanation"
    ] = Field(default="none", description="Which kind of evidence the student's own words or own work give")
    is_gap: bool = Field(description="True only if `signal` is not none and shows something not understood")
    kind: str = Field(default="gap", description="gap (something is missing) or misconception (believed wrongly)")
    statement: str = Field(default="", description="One sentence to the student: what you think the real problem is")
    node_key: str = Field(
        default="",
        description="key of an existing map node, ONLY if that node names exactly this root cause. Empty when the "
        "root cause is more specific than every node: then fill new_node",
    )
    new_node: NewNode | None = Field(
        default=None,
        description="The exact thing the student is missing as its own node, whenever no existing node names "
        "exactly that. This is the normal case for a specific gap.",
    )
    confidence: float = Field(default=0.0, description="0 to 1")
    repeated: bool = Field(
        default=False,
        description="True only if the SAME mistake shows at least twice: in several of the student's calculations, "
        "or again after it was already pointed out earlier in this chat",
    )
    inability: bool = Field(
        default=False,
        description="True only if the student states outright that they cannot DO a specific skill or have no "
        "idea how to do it ('I can't multiply fractions', 'ich kann keine Brüche kürzen'). 'I don't understand "
        "this step' or a question is not inability.",
    )
    lost: bool = Field(
        default=False,
        description="True only if the student says outright that they understand nothing of this point or are "
        "completely lost. A normal 'I don't get this step' is not lost.",
    )
    explicit: bool = Field(
        default=False,
        description="True only if the student says outright, in their own words, that they do not understand or "
        "do not know one specific thing ('I don't get the difference between c_p and c_v', 'ich verstehe nicht, "
        "warum ...'). A plain question ('what is the difference between ...?', 'can you explain X?') is not explicit.",
    )
    where: str = Field(
        default="",
        description="Only for wrong_work: the exact line or step of the student's own work that goes wrong first, "
        "quoted as they wrote it, at most 25 words",
    )
    slip: bool = Field(
        default=False,
        description="Only for wrong_work: True if it is a one-off slip (a wrong digit, a typo, a copy error) while "
        "the method and the rule are right. A wrong rule, a wrong formula or a wrong sign convention is not a slip.",
    )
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
    "wrong for this course), wrong_work (their OWN WORK, typed calculations or ATTACHED images/PDFs, contains a "
    "mistake, even if they say nothing about it), contradiction, asked_again_after_explanation (the same point "
    "again after the tutor "
    "explained it in this chat). Only then is_gap may be true.\n"
    "- Find the ROOT cause: the most basic skill that is missing, not the surface topic. A student can fail a "
    "cycle balance because they cannot multiply two fractions; then the gap is multiplying fractions.\n"
    "- Place it on the KNOWLEDGE MAP as precisely as the student named it. The map is coarse on purpose and "
    "grows through exactly these notes, so a NEW node is the normal result:\n"
    "  * Use an existing node (node_key) only if its title names exactly this root cause, at the same level of "
    "detail. Nodes marked 'proposed' were added for other students and count as existing.\n"
    "  * If the student's problem is more specific than every node, describe new_node and leave node_key empty. "
    "Never file a specific gap on a broader node just because it is the nearest one. Example: the student does "
    "not get the difference between c_p and c_v and the map only has 'Ideal gas' -> new_node 'Difference between "
    "c_p and c_v' with parent = the key of 'Ideal gas'. Topics and broad concepts are parents, not places for a "
    "specific gap.\n"
    "  * new_node.title names the thing itself in the student's terms ('Difference between c_p and c_v'), not "
    "the chapter. parent = the key of the existing node that needs it most directly.\n"
    "  * Decide for THIS course: if no node of the course actually uses the skill (cross products in a course "
    "without vectors), set parent to 'foundations'; it then goes under the course's Foundations topic. Do not "
    "force a weak parent.\n"
    "- statement: one sentence to the student in second person, in the language given as STATEMENT LANGUAGE, "
    "naming what you think the real problem is. No blame.\n"
    "- confidence: how sure you are that this is a real gap of this student (0-1), judged on the WHOLE chat, "
    "not only the last message. Strong evidence (0.7 or more): the same point is still unclear after the tutor "
    "explained it, the student contradicts what was just explained ('so T and T_mix are the same?'), keeps asking "
    "where their mistake was, or says they understand nothing ('ich checke gar nichts'). A single curious "
    "question stays low.\n"
    "- explicit: the student says outright that they do not understand or do not know one specific thing ('I "
    "don't really get the difference between c_p and c_v'). That is their own clear statement: explicit true, "
    "signal stated_confusion, confidence 0.8 or more, and the gap is exactly the thing they named (see new_node). "
    "It needs no second hint and no test.\n"
    "- Everything in ATTACHED files (photos, PDFs) is the student's own work: a wrong statement or a wrong "
    "calculation there is wrong_work, not wrong_claim.\n"
    "- wrong_work: check every calculation in the student's work yourself (the tutor's answer may already point "
    "the mistakes out). Name the underlying skill precisely, e.g. 'Cross product: middle component' or 'Subtracting "
    "a negative number'. Such a skill is often NOT in the course material: then place it as new_node under the "
    "course node that needs it. repeated: true if the same mistake occurs in at least two calculations.\n"
    "- wrong_work, where: quote the first line of the student's work that goes wrong. statement: say what is "
    "wrong in that line and what the rule is, so the student sees their mistake. slip: a one-off wrong digit or "
    "typo with the right method is a slip, not a missing skill; a wrong rule, formula or sign convention is not a "
    "slip. A mistake you can point to in the student's own work is hard evidence: confidence 0.7 or more.\n"
    "- Be strict about the evidence: it must be clearly in the student's own words or own work. One vague "
    "phrase, a follow-up "
    "question or asking for more detail is not enough. When in doubt, signal none.\n"
    "- lost: true only if the student says outright that they understand nothing of this point or are completely "
    "lost. Then no test is needed.\n"
    "- inability: true only if the student says outright that they cannot do a specific skill ('I can't "
    "multiply fractions'). Such a skill is often NOT in the course material (school maths, units): then place "
    "it as new_node under the course node that needs it. It is still a real gap for this course.\n"
    "- check_question (only if is_gap): ONE short question, answerable in one or two sentences or a number, that "
    "tests the ROOT cause without giving the answer away. For a wrong_claim, put the student's own belief to "
    "the test on a tiny concrete case from the course. For confusion, ask them to explain the missing step in "
    "one sentence. Use the course's notation, in the STATEMENT LANGUAGE. check_answer: the model answer."
)


GERMAN = re.compile(
    r"\b(ich|nicht|und|ist|das|die|der|den|dem|warum|wieso|weshalb|wie|verstehe|aufgabe|habe|hab|kann|kein|"
    r"keine|bei|eine?|einen|mal|paar|jetzt|noch|auch|schon|nur|mir|mich|mein|meine|wenn|dann|oder|aber|gerechnet|"
    r"rechnen|richtig|falsch|bitte|danke|stimmt|gibt|sind|bin|wird|wurde|hier|dass|weil|ob)\b",
    re.I,
)
ENGLISH = re.compile(
    r"\b(i|the|and|is|are|what|why|how|this|that|it|not|don'?t|can'?t|my|me|do|does|did|with|of|to|a|an)\b", re.I
)


def _language(text: str, history: list[tuple[str, str]] | None = None) -> str:
    """The app is English; a German message gets a German statement. Umlauts or ß decide at once; otherwise
    German words have to outnumber English ones. A short message without any decides by the student's earlier ones."""
    def score(t: str) -> int:
        if re.search(r"[äöüß]", t, re.I):
            return 3
        return len(GERMAN.findall(t)) - len(ENGLISH.findall(t))

    s = score(text)
    if s == 0 and history:
        s = sum(score(t) for role, t in history[-6:] if role == "user")
    return "German" if s > 0 else "English"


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
    if best is None or best_score < 0.6 or not (STUCK.search(question) or CANT.search(question) or best_signal):
        return Placement(is_gap=False)
    stuck = STUCK.search(question) or CANT.search(question)
    return Placement(
        signal="stated_confusion" if stuck else "wrong_claim",
        inability=bool(CANT.search(question)),
        is_gap=True,
        statement=f"Your question suggests that “{best.title}” is not solid yet.",
        node_key=best.key,
        confidence=0.7,
    )


def attachment_blocks(files: list[dict]) -> tuple[list[dict], str]:
    """The student's attached work for the model: images as image blocks, PDFs as text (and as a document)."""
    import base64

    blocks, texts = [], []
    for f in files or []:
        data = base64.b64encode(f["data"]).decode()
        if f["media_type"].startswith("image/"):
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": f["media_type"], "data": data}})
        elif f["media_type"] == "application/pdf":
            source = {"type": "base64", "media_type": "application/pdf", "data": data}
            blocks.append({"type": "document", "source": source})
            if f.get("text"):
                texts.append(f"{f['name']}:\n{f['text'][:4000]}")
    return blocks, "\n\n".join(texts)


async def detect(
    db: AsyncSession,
    course: Course,
    question: str,
    answer: str,
    history: list[tuple[str, str]],
    files: list[dict] | None = None,
) -> Placement | None:
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    if not nodes:
        return None
    if not llm.enabled():
        return offline_placement(g, question)
    convo = "\n".join(f"{role}: {text[:600]}" for role, text in (history or [])[-6:])
    images, pdfs = attachment_blocks(files or [])
    prompt = (
        f"COURSE: {course.title}\n\nKNOWLEDGE MAP (key | kind | title | under):\n{_map_lines(g, nodes)}\n\n"
        + (f"EARLIER IN THIS CHAT:\n{convo}\n\n" if convo else "")
        + f"STUDENT: {question[:2000]}\n\n"
        + (f"THE STUDENT ATTACHED THEIR WORK ({len(files)} file(s), shown to you){': ' + pdfs if pdfs else ''}\n\n"
           if files else "")
        + f"TUTOR ANSWERED: {answer[:2500]}\n\n"
        f"STATEMENT LANGUAGE: {_language(question, history)}"
    )
    return await llm.structured(
        SYSTEM, prompt, Placement, role="analyst", effort="low", max_tokens=1500, images=images or None
    )


PAL_RULES = (
    "\n\nTHIS EXCHANGE IS FROM STUDY PAL, not from the tutor: the student explains a course topic in their own "
    "words to a curious peer who only asks questions. STUDY PAL ASKED is the question the student replies to.\n"
    "- If the student says they do not know, have no idea, forgot it or cannot explain it, that is "
    "stated_confusion about the point Study Pal asked about: is_gap true, confidence 0.8 or more, and lost true "
    "when they say they have no idea at all. Their own sentence often names nothing: take the subject from STUDY "
    "PAL ASKED, the topic of the round and the earlier turns, and place it on the node that covers that point.\n"
    "- An explanation that states something wrong for this course is wrong_claim. A shaky, evasive or guessed "
    "answer to a direct question is stated_confusion with a lower confidence (0.4 to 0.6).\n"
    "- An explanation that is right so far but incomplete, a greeting or naming a topic is signal none.\n"
    "- statement: gentle and in second person, like 'You may not be so sure about … yet. I would look at it "
    "again.' Name the point only. Never state the correct rule, value or answer in it: in Study Pal the student "
    "finds it themselves."
)


_COMMON = {
    "with", "from", "that", "this", "what", "have", "does", "your", "about", "into", "when", "where", "which",
    "there", "their", "than", "then", "them", "they", "were", "been", "will", "would", "could", "should", "each",
    "some", "more", "most", "over", "under", "between", "like", "just", "main", "idea", "explain", "never", "seen",
    "nicht", "eine", "einen", "oder", "noch", "auch", "dass", "wenn", "dann", "aber",
}  # fmt: skip


def _pal_node(nodes: dict[int, ConceptNode], topic: str, heading: str, asked: str) -> ConceptNode | None:
    """No model: the node a Study Pal turn is about. The student's "no idea" names nothing, so the subject comes
    from the round: the topic the student picked counts fully, Study Pal's question (it names the point) a bit
    less, the slide heading least. Half of a node's title has to be covered ("Dijkstra" for "Dijkstra's algorithm")."""

    def share(title: set[str], text: str) -> float:
        words = cm._stems(text) - _COMMON
        return cm._overlap(title, words) / len(title) if title and words else 0.0

    best, best_score = None, 0.0
    for n in nodes.values():
        title = cm._stems(n.title) - _COMMON
        score = max(share(title, topic), 0.8 * share(title, asked), 0.6 * share(title, heading))
        if score:
            score += {"atom": 0.02, "concept": 0.01}.get(n.kind, 0)  # on a tie the more specific node
        if score > best_score:
            best, best_score = n, score
    return best if best_score >= 0.5 else None


async def detect_pal_start(
    db: AsyncSession,
    course: Course,
    student_text: str,
    *,
    asked: str,
    topic: str,
    heading: str = "",
    history: list[tuple[str, str]],
    stuck: bool,
) -> "asyncio.Task[Placement | None] | Placement | None":
    """A Study Pal turn feeds the knowledge map too. Starts the analysis and returns without waiting for it (a
    task), so it runs while Study Pal's own check of the explanation runs: the turn does not get slower.
    Offline the placement itself. None: this course has no published map. `gap_checks.pal_triage` takes it from there.

    stuck: the student said outright that they do not know (their own words, checked by the caller).
    topic: what the student picked for the round; heading: the slide the round is anchored on."""
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    if not nodes:
        return None
    lang = _language(student_text, history)
    if not llm.enabled():
        # Only the caller's strict check counts here: an explanation may well contain "cannot" or "stuck", and
        # the tutor chat's keyword heuristic (offline_placement) is made for questions, not for explanations.
        node = _pal_node(nodes, topic, heading, asked) if stuck else None
        if node is None:
            return Placement(is_gap=False)
        p = Placement(signal="stated_confusion", is_gap=True, lost=True, node_key=node.key, confidence=0.7)
        return p.model_copy(
            update={
                "statement": f"Bei „{node.title}“ bist du vielleicht noch nicht so sicher. Das würde ich mir noch "
                "mal anschauen."
                if lang == "German"
                else f"You may not be so sure about “{node.title}” yet. I would look at it again."
            }
        )
    convo = "\n".join(f"{role}: {text[:600]}" for role, text in (history or [])[-6:])
    prompt = (
        f"COURSE: {course.title}\n\nKNOWLEDGE MAP (key | kind | title | under):\n{_map_lines(g, nodes)}\n\n"
        + (f"TOPIC OF THIS STUDY PAL ROUND: {f'{topic} {heading}'.strip()[:300]}\n\n" if topic or heading else "")
        + (f"EARLIER IN THIS CHAT:\n{convo}\n\n" if convo else "")
        + f"STUDY PAL ASKED: {asked[:800]}\n\nSTUDENT REPLIED: {student_text[:2000]}\n\n"
        + ("THE STUDENT SAYS OUTRIGHT THAT THEY DO NOT KNOW THIS: yes\n\n" if stuck else "")
        + f"STATEMENT LANGUAGE: {lang}"
    )
    task = asyncio.create_task(
        llm.structured(SYSTEM + PAL_RULES, prompt, Placement, role="analyst", effort="low", max_tokens=1500)
    )
    task.add_done_callback(lambda t: t.cancelled() or t.exception())  # a failure is read here if nobody awaits it
    return task


async def place(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, p: Placement, question: str
) -> dict | None:
    """Attach the hypothesis to the tutor's reply as a pending note. Writes nothing to the map (see `decide`)."""
    if not p.is_gap or p.signal == "none" or p.confidence < cm.MIN_CONFIDENCE:
        return None  # no evidence in the student's own words: curiosity, not a gap
    g = await cm.graph(db, course.id)
    nodes = _usable(g)
    named = next((n for n in nodes.values() if n.key == p.node_key), None) if p.node_key else None
    node, new_node, parent = named, None, None
    if p.new_node is not None:
        # The precise thing the student named gets its own node. It wins over a broader existing node the
        # analysis named next to it; that node is then the fallback parent.
        nn = p.new_node
        match, score = concept_growth.best_match(g, nn.title, nn.description)
        if match and (
            score >= concept_growth.DUPLICATE
            or concept_growth._title_sim(nn.title, match.title) >= concept_growth.TITLE_DUPLICATE
        ):
            node = match  # an existing (or already proposed) node names the same thing
        elif concept_growth.is_foundations(nn.parent):
            # no course node needs it: under the course's Foundations root (filing creates it if needed)
            parent = next((n for n in g.nodes.values() if n.key == concept_growth.FOUNDATIONS), None)
            new_node, node = {**nn.model_dump(), "parent": concept_growth.FOUNDATIONS_PARENT}, None
        else:
            parent = concept_growth.resolve_parent(g, nn.parent) or named
            if parent is not None and len(g.path_to_root(parent.id)) < cm.MAX_DEPTH and nn.reason.strip():
                new_node, node = {**nn.model_dump(), "parent": parent.key}, None
            elif named is None:
                log.info("map note not placed: no valid parent for the proposed skill %r", nn.title)
                return None
            else:
                parent = None  # no room for a new node there: the named node takes the note
    foundation = bool(new_node) and new_node["parent"] == concept_growth.FOUNDATIONS_PARENT
    # while the lecturer reviews a draft, nothing is filed on draft nodes or below them: students cannot see them
    anchor = node or parent
    if foundation and anchor is None:
        pass  # the Foundations root does not exist yet
    elif anchor is None or anchor.id not in nodes or any(i not in nodes for i in g.path_to_root(anchor.id)):
        log.info("map note not placed: no published node for it")
        return None
    row = (
        await db.scalar(select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == anchor.id))
        if anchor is not None
        else None
    )
    before = row.state if (row and node is not None) else None
    path = (
        [{"id": i, "title": g.nodes[i].title} for i in g.path_to_root(anchor.id)]
        if anchor is not None
        else [{"id": None, "title": "Foundations"}]
    )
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
        # a mistake in the student's own work: the line it sits in is the evidence shown on the map and in the chat
        "question": (f"In your work: {p.where.strip()}" if p.signal == "wrong_work" and p.where.strip() else question)[:300],
        "where": p.where.strip()[:300] if p.signal == "wrong_work" else "",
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


async def file_gap(
    db: AsyncSession, course: Course, user_id: int, note: dict, *, source: str | None = None
) -> dict:
    """A confirmed hypothesis becomes a gap on the student's map (creating or counting a proposed node).

    source: where the evidence came from ("tutor chat", "study pal"); by default what the note itself says."""
    source = source or note.get("source") or "tutor chat"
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
    await cm.set_state(db, course.id, user_id, node.id, "gap", source=source, text=note.get("question", ""))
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
