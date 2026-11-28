"""Reusable guardrail checks: citations, grounding in the lecture, lecture notation and vocabulary, anonymity."""

import re

from app.agents.harness import RunContext
from app.agents.tools import sources
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, lexical_verification

_REF = re.compile(r"\[(S\d+)\]")
# Formula-like snippets: function applications such as OPT(i, w), Θ(n log n), d(v) or equations with "=".
_FORMULA = re.compile(r"[A-Za-zΘΩΟ_][\w_]*\([^()]{1,40}\)(?:\s*=\s*[^,;.]{1,40})?")


def valid_refs(ctx: RunContext) -> set[str]:
    return {f"S{i}" for i in range(1, len(sources(ctx)) + 1)}


def strip_invalid_refs(text: str, valid: set[str]) -> tuple[str, list[str]]:
    """Remove citations of sources the agent never read."""
    bad = [r for r in _REF.findall(text) if r not in valid]
    return _REF.sub(lambda m: m.group(0) if m.group(1) in valid else "", text), bad


def supported(text: str, hits: list[Hit], threshold: float = 0.5) -> bool:
    """Lexical support: most content words of `text` appear in the given sources."""
    tokens = tokenize(text)
    if not tokens or not hits:
        return False
    source_tokens = set(tokenize(" ".join(f"{h.heading} {h.text}" for h in hits)))
    return sum(t in source_tokens for t in tokens) / len(tokens) >= threshold


def cited_hits(ctx: RunContext, refs: list[str]) -> list[Hit]:
    registry = sources(ctx)
    return [
        registry[int(r[1:]) - 1]
        for r in refs
        if r.startswith("S") and r[1:].isdigit() and 0 < int(r[1:]) <= len(registry)
    ]


def foreign_notation(text: str, hits: list[Hit]) -> list[str]:
    """Formula snippets in `text` that do not occur in any source (normalised for spaces)."""

    def norm(s: str) -> str:
        return re.sub(r"\s+", "", s)

    corpus = norm(" ".join(h.text for h in hits))
    return [f for f in _FORMULA.findall(text) if norm(f.split("=")[0]) not in corpus]


def unknown_vocabulary(text: str, vocabulary: set[str]) -> float:
    """Share of content words that never occur in the course material."""
    tokens = [t for t in tokenize(text) if len(t) >= 4 and not t.isdigit()]
    if not tokens:
        return 0.0
    return sum(t not in vocabulary for t in tokens) / len(tokens)


def verification_lines(ctx: RunContext, answer: str) -> dict:
    return lexical_verification(sources(ctx), answer)
