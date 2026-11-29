"""The concept map grows with what students actually get wrong.

When the error-analysis agent finds a root cause that no node covers, it proposes a new node under an
existing parent. The backend
- reuses an existing node when the proposal is a near-duplicate (title/description similarity),
- only attaches below an existing node (no orphans, no cycles: a new node is always a leaf), within MAX_DEPTH,
- stores it as status "proposed" (approved False): visible to the students who have it as a gap and to staff,
  hidden from everyone else until a lecturer confirms, merges or rejects it,
- counts evidence, so staff see the proposals that many students hit first.
"""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConceptEdge, ConceptNode, ConceptState, Course
from app.services import concept_map as cm
from app.services.embedding_service import cosine, embed, normalize

DUPLICATE = 0.82  # cosine of title + description
TITLE_DUPLICATE = 0.9
PARENT_MATCH = 0.55
VISIBLE = ("confirmed", "proposed")
# a basic skill no course node needs (vectors in a thermodynamics course) goes under this per-course root
FOUNDATIONS = "x-foundations"
FOUNDATIONS_PARENT = "foundations"  # what the analysing agent writes as parent for such a skill


def _text(title: str, description: str = "") -> str:
    return f"{title}. {title}. {description}"


_SUFFIXES = ("ications", "ication", "ations", "ation", "ings", "ing", "ions", "ion", "ies", "es", "s", "ed")


def _stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _same_word(x: str, y: str) -> bool:
    """One word in two forms: "fraction"/"fractions", "multiplying"/"multiplication" (stems "multiply"/"multipl").
    Different words with a shared start stay different: "transfer"/"transformation", "thermodynamic"/"thermometer"."""
    a, b = _stem(x), _stem(y)
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 5 and long_.startswith(short) and len(long_) - len(short) <= 3


def _title_sim(a: str, b: str) -> float:
    """Word overlap of two titles (Jaccard), counting word forms as the same word."""
    ta, tb = set(normalize(a).split()), set(normalize(b).split())
    if not ta or not tb:
        return 0.0
    matched = sum(any(_same_word(x, y) for y in tb) for x in ta)
    return matched / max(len(ta) + len(tb) - matched, 1)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize(text))[:48].strip("-") or "node"


def best_match(g: cm.Graph, title: str, description: str = "") -> tuple[ConceptNode | None, float]:
    vec = embed(_text(title, description))
    best, score = None, 0.0
    for n in g.nodes.values():
        if n.status not in VISIBLE:
            continue
        s = max(cosine(vec, embed(_text(n.title, n.description))), _title_sim(title, n.title))
        if s > score:
            best, score = n, s
    return best, score


def resolve_parent(g: cm.Graph, parent: str) -> ConceptNode | None:
    """Parent by key, exact title, or the most similar confirmed node."""
    for n in g.nodes.values():
        if n.status == "confirmed" and (n.key == parent or n.title.lower() == parent.lower()):
            return n
    candidates = {i: n for i, n in g.nodes.items() if n.status == "confirmed"}
    vec = embed(_text(parent))
    scored = sorted(
        ((max(cosine(vec, embed(_text(n.title, n.description))), _title_sim(parent, n.title)), n)
         for n in candidates.values()),
        key=lambda x: -x[0],
    )
    return scored[0][1] if scored and scored[0][0] >= PARENT_MATCH else None


async def foundations(db: AsyncSession, course: Course) -> ConceptNode:
    """The course's root for basic skills that no course node needs. Created on first use as a proposed topic,
    so it shows only to the students with a gap below it and to staff (see hide_from)."""
    node = await db.scalar(
        select(ConceptNode).where(ConceptNode.course_id == course.id, ConceptNode.key == FOUNDATIONS)
    )
    if node is not None:
        if node.status in ("rejected", "merged"):
            node.status, node.approved = "proposed", False
        return node
    g = await cm.graph(db, course.id)
    node = ConceptNode(
        course_id=course.id,
        key=FOUNDATIONS,
        title="Foundations",
        description="Basic skills from outside this course that students needed and did not have.",
        kind="topic",
        order=max((n.order for n in g.nodes.values()), default=0) + 1,
        refs=[],
        misconceptions=[],
        check={},
        source="analysis",
        approved=False,
        status="proposed",
        evidence_count=0,
    )
    db.add(node)
    await db.flush()
    return node


def is_foundations(parent: str) -> bool:
    return parent.strip().lower() in (FOUNDATIONS_PARENT, FOUNDATIONS, "")


async def propose(
    db: AsyncSession,
    course: Course,
    *,
    title: str,
    description: str,
    parent: str,
    reason: str,
    typical_mistake: str = "",
    check: dict | None = None,
    kind: str = "atom",
) -> tuple[ConceptNode, str]:
    """Find or create the node for a root cause. Returns (node, 'existing' | 'evidence' | 'created').
    parent "foundations" puts it under the course's Foundations root (created on first use)."""
    g = await cm.graph(db, course.id)
    match, score = best_match(g, title, description)
    if match and (score >= DUPLICATE or _title_sim(title, match.title) >= TITLE_DUPLICATE):
        if match.status == "proposed":
            match.evidence_count += 1
            return match, "evidence"
        return match, "existing"
    if is_foundations(parent):  # no course node needs it: the analysing agent decided it is a foundation
        par = await foundations(db, course)
        g = await cm.graph(db, course.id)
    else:
        par = resolve_parent(g, parent)
    if par is None:
        raise LookupError(f"no confirmed node matches the parent '{parent}'")
    if len(g.path_to_root(par.id)) >= cm.MAX_DEPTH:
        raise ValueError("the map is already at its maximum depth below this parent")
    if not reason.strip():
        raise ValueError("a new edge needs a reason")
    key = f"x-{_slug(title)}"
    taken = {n.key for n in g.nodes.values()}
    suffix = 2
    while key in taken:
        key, suffix = f"x-{_slug(title)}-{suffix}", suffix + 1
    node = ConceptNode(
        course_id=course.id,
        key=key,
        title=title[:200],
        description=description,
        kind=kind if kind in ("concept", "atom") else "atom",
        order=max((n.order for n in g.nodes.values()), default=0) + 1,
        refs=[],
        misconceptions=[{"id": "m1", "label": typical_mistake, "signals": [], "type": "misconception"}]
        if typical_mistake
        else [],
        check=check or {},
        source="analysis",
        approved=False,
        status="proposed",
        evidence_count=1,
    )
    db.add(node)
    await db.flush()
    db.add(ConceptEdge(course_id=course.id, parent_id=par.id, child_id=node.id, reason=reason[:500]))
    await db.flush()
    return node, "created"


async def proposals(db: AsyncSession, course_id: int) -> list[dict]:
    """Staff review list, most evidence first."""
    g = await cm.graph(db, course_id)
    # the Foundations root is managed automatically: staff review the skills under it, not the root itself
    rows = [n for n in g.nodes.values() if n.status == "proposed" and n.key != FOUNDATIONS]
    rows.sort(key=lambda n: (-n.evidence_count, n.id))
    edges = (await db.scalars(select(ConceptEdge).where(ConceptEdge.course_id == course_id))).all()
    reason = {e.child_id: e.reason for e in edges}
    out = []
    for n in rows:
        similar, score = None, 0.0
        vec = embed(_text(n.title, n.description))
        for o in g.nodes.values():
            if o.id != n.id and o.status == "confirmed":
                s = cosine(vec, embed(_text(o.title, o.description)))
                if s > score:
                    similar, score = o, s
        out.append(
            {
                **cm.node_json(n),
                "status": n.status,
                "evidence_count": n.evidence_count,
                "parents": [{"id": p, "title": g.nodes[p].title} for p in g.parents[n.id]],
                "reason": reason.get(n.id, ""),
                "typical_mistake": (n.misconceptions or [{}])[0].get("label", ""),
                "check": n.check,
                "most_similar": (
                    {"id": similar.id, "title": similar.title, "score": round(score, 2)} if similar else None
                ),
            }
        )
    return out


async def review(db: AsyncSession, course_id: int, node_id: int, action: str, into: int | None = None) -> ConceptNode:
    """Staff decision on a proposed node: confirm | reject | merge (into another node)."""
    node = await db.get(ConceptNode, node_id)
    if node is None or node.course_id != course_id or node.status != "proposed":
        raise LookupError("no proposed node with this id in the course")
    if node.key == FOUNDATIONS:
        raise ValueError("Foundations is managed automatically: review the skills under it")
    if action == "confirm":
        node.status, node.approved = "confirmed", True
        # a confirmed skill under the Foundations root needs the root confirmed too, or it would hang loose
        g = await cm.graph(db, course_id)
        for a in g.path_to_root(node.id)[:-1]:
            if g.nodes[a].status == "proposed" and g.nodes[a].key == FOUNDATIONS:
                g.nodes[a].status, g.nodes[a].approved = "confirmed", True
    elif action == "reject":
        node.status, node.approved = "rejected", False
    elif action == "merge":
        target = await db.get(ConceptNode, into) if into else None
        if target is None or target.course_id != course_id or target.status != "confirmed" or target.id == node.id:
            raise ValueError("merge needs a confirmed target node in the same course")
        states = (await db.scalars(select(ConceptState).where(ConceptState.node_id == node.id))).all()
        for st in states:
            existing = await db.scalar(
                select(ConceptState).where(ConceptState.user_id == st.user_id, ConceptState.node_id == target.id)
            )
            if existing is None:
                st.node_id = target.id
            else:
                existing.evidence = [*existing.evidence, *st.evidence][-cm.MAX_EVIDENCE:]
                if st.state == "gap":
                    existing.state = "gap"
                await db.delete(st)
        if node.misconceptions:
            target.misconceptions = [*target.misconceptions, *node.misconceptions]
        node.status, node.approved, node.merged_into_id = "merged", False, target.id
    else:
        raise ValueError("action must be confirm, reject or merge")
    await db.commit()
    return node


async def hide_from(db: AsyncSession, g: cm.Graph, user_id: int, *, staff: bool) -> set[int]:
    """Node ids a viewer must not see: rejected/merged always, proposed unless staff or it is the viewer's own
    (or above one of the viewer's own, like the Foundations root)."""
    hidden = {i for i, n in g.nodes.items() if n.status in ("rejected", "merged")}
    proposed = {i for i, n in g.nodes.items() if n.status == "proposed"}
    if proposed and not staff:
        own = set(
            (
                await db.scalars(
                    select(ConceptState.node_id).where(
                        ConceptState.user_id == user_id, ConceptState.node_id.in_(proposed)
                    )
                )
            ).all()
        )
        hidden |= proposed - own
    # nothing hangs loose: a visible node's proposed ancestors (the Foundations root) stay visible
    for i in [i for i in g.nodes if i not in hidden]:
        hidden -= {a for a in g.path_to_root(i) if a in proposed and g.nodes[a].status == "proposed"}
    # ... and the Foundations root goes away while nothing visible hangs below it
    root = next((i for i, n in g.nodes.items() if n.key == FOUNDATIONS), None)
    if root is not None and not staff and not any(c not in hidden for c in g.children.get(root, [])):
        hidden.add(root)
    return hidden
