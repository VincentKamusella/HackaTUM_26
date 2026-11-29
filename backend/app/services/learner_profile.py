"""What the tutor knows about one learner, read fresh for every answer.

Three signals, all stored already, none of them trained into a model:
- progress: the state of every node on the student's knowledge map (own estimate, or proven by a check question)
- mistakes: gaps that an analysed upload or the tutor chat filed on the map
- feedback: which kind of explanation the student keeps asking for, and a thumbs-down on the last answer

`load` builds the profile, `render` turns it into the LEARNER STATE block of the tutor prompt, `confirm` checks
what the model says it adapted to against the real map. `draft` maps a student's own words onto the map for the
self-assessment at the start.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConceptNode, Course, TutorMessage
from app.services import concept_map as cm
from app.services import llm

PROOFS = {
    "self-assessment": "own estimate",
    cm.PROOF: "proven in a check question",
    "exam upload": "seen in an uploaded solution",
    "tutor chat": "found in the tutor chat",
    "study pal": "could not explain it to Study Pal",
}
HEADS = {
    "mastered": "CAN DO (start from these, do not re-explain them)",
    "partly": "PARTLY (one sentence of refresher, then go on)",
    "gap": "CANNOT YET (explain these from the ground up before you use them)",
}
STYLES = ("simple", "deeper", "example")
RECENT = 12  # tutor answers looked at for the feedback signal
MAX_ADAPTED = 4


@dataclass
class Entry:
    id: int
    title: str
    kind: str
    state: str  # mastered | partly | gap
    proof: str
    builds_on: list[tuple[str, str]] = field(default_factory=list)  # (title, state) of the rated nodes below


@dataclass
class Profile:
    entries: list[Entry] = field(default_factory=list)  # rated nodes only
    total: int = 0  # nodes this student can see
    prefers: str | None = None  # simple | deeper | example: asked for at least twice lately
    disliked_last: bool = False  # thumbs-down on the newest answer

    def count(self, state: str) -> int:
        return sum(e.state == state for e in self.entries)

    @property
    def level(self) -> str:
        """new (nothing rated) | beginner | mixed | advanced. A summary for the prompt and the chat badge."""
        if not self.entries:
            return "new"
        known, gaps = self.count("mastered"), self.count("gap")
        if self.total and known / self.total >= 0.6 and gaps <= 1:
            return "advanced"
        if gaps >= max(known, 1):
            return "beginner"
        return "mixed"

    def touching(self, text: str) -> list[Entry]:
        """Rated nodes the text names (no model: by the words of the node title)."""
        words = cm._stems(text)
        out = []
        for e in self.entries:
            title = cm._stems(e.title)
            if title and cm._overlap(title, words) >= max(1, (len(title) + 1) // 2):
                out.append(e)
        return out


async def visible(db: AsyncSession, course_id: int, user_id: int) -> tuple[cm.Graph, dict[int, ConceptNode]]:
    """The published map as this student sees it (no drafts, no other students' proposals)."""
    from app.services.concept_growth import hide_from

    g = await cm.graph(db, course_id)
    hidden = await hide_from(db, g, user_id, staff=False)
    hidden |= {i for i, n in g.nodes.items() if n.status == "confirmed" and not n.approved}
    return g, {i: n for i, n in g.nodes.items() if i not in hidden}


async def load(db: AsyncSession, course_id: int, user_id: int, *, feedback: bool = True) -> Profile:
    g, nodes = await visible(db, course_id, user_id)
    states = await cm._states(db, course_id, user_id)
    rated = {i: s for i, s in states.items() if i in nodes and s.state in HEADS}
    entries = []
    for i, row in rated.items():
        source = row.evidence[-1].get("source") if row.evidence else "self-assessment"
        below = [(nodes[c].title, rated[c].state) for c in g.children[i] if c in rated]
        entries.append(Entry(i, nodes[i].title, nodes[i].kind, row.state, PROOFS.get(source, source), below))
    profile = Profile(entries=entries, total=len(nodes))
    if feedback:
        metas = (
            await db.scalars(
                select(TutorMessage.meta)
                .where(
                    TutorMessage.course_id == course_id,
                    TutorMessage.user_id == user_id,
                    TutorMessage.role == "assistant",
                )
                .order_by(TutorMessage.id.desc())
                .limit(RECENT)
            )
        ).all()
        asked = [m.get("style") for m in metas if m]
        top = max(STYLES, key=asked.count)
        profile.prefers = top if asked.count(top) >= 2 else None
        profile.disliked_last = bool(metas and (metas[0] or {}).get("feedback") == "down")
    return profile


def render(p: Profile) -> str:
    """The LEARNER STATE block of the tutor prompt; empty when there is nothing to adapt to."""
    lines = []
    if p.entries:
        lines.append(
            f"Level: {p.level} ({p.count('mastered')} can do, {p.count('partly')} partly, {p.count('gap')} cannot yet, "
            f"{p.total - len(p.entries)} of {p.total} not rated)"
        )
        for state, head in HEADS.items():
            items = []
            for e in (e for e in p.entries if e.state == state):
                item = f"{e.title} [{e.kind}; {e.proof}]"
                if state != "mastered" and e.builds_on:
                    item += " builds on: " + ", ".join(f"{t} ({HEADS[s].split(' (')[0].lower()})" for t, s in e.builds_on)
                items.append(item)
            if items:
                lines.append(f"{head}:\n" + "\n".join(f"  - {i}" for i in items))
    if p.prefers:
        want = {
            "simple": "simpler explanations: plain words, short steps",
            "deeper": "deeper explanations: derivations and the why behind them",
            "example": "worked examples: show a concrete example early",
        }[p.prefers]
        lines.append(f"FEEDBACK: this student repeatedly asked for {want}. Make that the default.")
    if p.disliked_last:
        lines.append("FEEDBACK: the student marked your last answer as not helpful. Take a different angle this time.")
    return "\n".join(lines)


def confirm(p: Profile, claimed: list[tuple[str, str]]) -> list[dict]:
    """Keep only adaptations that name a node this student really rated; the state comes from the map, not the model."""
    by_title = {e.title.strip().lower(): e for e in p.entries}
    out, seen = [], set()
    for title, how in claimed:
        e = by_title.get((title or "").strip().lower())
        if e is None or e.id in seen or not (how or "").strip():
            continue
        seen.add(e.id)
        out.append({"node_id": e.id, "title": e.title, "state": e.state, "how": how.strip()[:160]})
    return out[:MAX_ADAPTED]


# --- self-assessment at the start: the student's own words -> ratings on the map -----------------------------


class DraftItem(BaseModel):
    node_key: str = Field(description="key of a node from the KNOWLEDGE MAP")
    rating: Literal["not_yet", "partly", "got_it"]
    reason: str = Field(default="", description="The student's words this rests on, at most 12 words")


class Draft(BaseModel):
    items: list[DraftItem] = Field(default_factory=list)


DRAFT_SYSTEM = (
    "A student describes in their own words what they already know in a course. Map it onto the course's knowledge "
    "map. Rate a node only if the student's words clearly speak about it.\n"
    "- got_it: they say they can do it, know it well, or did it before.\n"
    "- partly: heard of it, unsure, rusty.\n"
    "- not_yet: they say they do not know it, never had it, or do not understand it.\n"
    "A statement about a whole topic goes on the topic node, not on every node below it. Never guess beyond the "
    "words: when the student says nothing about a node, leave it out. Judge by meaning, in any language."
)
_NEGATION = re.compile(r"\b(not|never|no idea|don'?t|can'?t|cannot|nicht|nie|kein\w*|keine ahnung)\b", re.I)
_UNSURE = re.compile(r"\b(partly|a bit|somewhat|unsure|rusty|roughly|teilweise|ein bisschen|etwas|unsicher|grob)\b", re.I)


async def draft(db: AsyncSession, course: Course, user_id: int, text: str) -> list[dict]:
    """A proposal the student confirms or changes in the self-assessment; nothing is saved here."""
    g, nodes = await visible(db, course.id, user_id)
    text = text.strip()[:2000]
    if not nodes or not text:
        return []
    by_key = {n.key: n for n in nodes.values()}
    if llm.enabled():
        lines = "\n".join(
            f"{n.key} | {n.kind} | {n.title} | under: "
            + (", ".join(nodes[p].title for p in g.parents[i] if p in nodes) or "-")
            for i, n in nodes.items()
        )
        out = await llm.structured(
            DRAFT_SYSTEM,
            f"COURSE: {course.title}\n\nKNOWLEDGE MAP (key | kind | title | under):\n{lines}\n\nSTUDENT: {text}",
            Draft,
            role="analyst",
            effort="low",
            max_tokens=2000,
        )
        items = out.items if out else []
    else:  # no model: a sentence that names a node rates it; a negation in that sentence makes it "not yet"
        items = []
        for sentence in re.split(r"[.!?;\n]+", text):
            words = cm._stems(sentence)
            for n in nodes.values():
                title = cm._stems(n.title)
                if title and cm._overlap(title, words) >= max(1, (len(title) + 1) // 2):
                    rating = "not_yet" if _NEGATION.search(sentence) else "partly" if _UNSURE.search(sentence) else "got_it"
                    items.append(DraftItem(node_key=n.key, rating=rating, reason=sentence.strip()[:80]))
    seen, result = set(), []
    for item in items:  # only nodes that exist and that this student can see
        node = by_key.get(item.node_key)
        if node is None or node.id in seen:
            continue
        seen.add(node.id)
        result.append({"node_id": node.id, "title": node.title, "rating": item.rating, "reason": item.reason[:120]})
    return result


async def assess(db: AsyncSession, course: Course, user_id: int, ratings: list[tuple[int, str]]) -> dict:
    """Save a whole self-assessment. "Got it" runs first because it also marks the nodes below; the more specific
    ratings of single nodes are applied after it and win."""
    _, nodes = await visible(db, course.id, user_id)
    chosen = {node_id: rating for node_id, rating in ratings if node_id in nodes}
    order = sorted(chosen.items(), key=lambda kv: kv[1] != "got_it")
    for node_id, rating in order:
        await cm.rate_node(db, course, user_id, nodes[node_id], rating)
    profile = await load(db, course.id, user_id, feedback=False)
    return {
        "saved": len(chosen),
        "level": profile.level,
        "can_do": profile.count("mastered"),
        "partly": profile.count("partly"),
        "cannot_yet": profile.count("gap"),
    }
