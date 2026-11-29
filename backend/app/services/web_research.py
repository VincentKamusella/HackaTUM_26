"""Research agent, web part: what the course material does not cover is looked up on the web.

Uses the OpenAI Responses API with its `web_search` tool (OPENAI_API_KEY, model WEB_RESEARCH_MODEL). The result is a
short, sourced explanation for a university student, formulas in LaTeX, plus the pages it cites. It is reference
material for the analysing agent and for the student; it is never presented as course material.
"""

import logging
import re
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)
URL = "https://api.openai.com/v1/responses"
_cache: dict[tuple[int, str], dict] = {}  # (course id, normalised question) -> result, per process

INSTRUCTIONS = (
    "You are the research agent of a university course. The course material does not cover what the student is "
    "talking about, so search the web for exactly that (the student's own words; not other parts of the course) and "
    "write a short, correct reference explanation for a university student. If the student states something wrong, "
    "make the correct statement and its conditions clear. "
    "3 to 6 sentences, in {language}. Name the key relations; write every formula in LaTeX between $...$ (for "
    "example $c_p - c_v = R$). Prefer textbooks, university pages and encyclopedias. No preamble, no follow-up "
    "questions, no links in the text: the sources are listed separately."
)


def enabled() -> bool:
    return bool(get_settings().openai_api_key.strip())


def _clean_url(url: str) -> str:
    """Drop tracking parameters (utm_*) the search adds."""
    parts = urlsplit(url)
    query = "&".join(q for q in parts.query.split("&") if q and not q.startswith("utm_"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _strip_inline_links(text: str) -> str:
    """The model sometimes still cites inline as ([site](url)); the sources are shown separately."""
    text = re.sub(r"\s*\(\[[^\]]+\]\([^)]+\)\)", "", text)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text).strip()


async def lookup(course_id: int, course_title: str, question: str, language: str = "en") -> dict | None:
    """{"summary": markdown with LaTeX, "sources": [{"title", "url"}]} or None (no key, no answer, error)."""
    if not enabled() or not question.strip():
        return None
    key = (course_id, " ".join(question.lower().split())[:300])
    if key in _cache:
        return _cache[key]
    cfg = get_settings()
    body = {
        "model": cfg.web_research_model,
        "tools": [{"type": "web_search"}],
        "instructions": INSTRUCTIONS.format(language="German" if language == "de" else "English"),
        "input": f"COURSE (context only): {course_title}\nWHAT THE STUDENT SAID: {question[:1500]}",
    }
    try:
        async with httpx.AsyncClient(timeout=90) as http:
            res = await http.post(URL, json=body, headers={"Authorization": f"Bearer {cfg.openai_api_key.strip()}"})
        data = res.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("web research not reachable: %s", exc.__class__.__name__)
        return None
    if res.status_code >= 400:
        log.warning("web research refused: %s", (data.get("error") or {}).get("message", res.status_code))
        return None
    texts, sources, seen = [], [], set()
    for item in data.get("output", []):
        for part in item.get("content") or []:
            if part.get("type") != "output_text":
                continue
            texts.append(part.get("text", ""))
            for a in part.get("annotations") or []:
                if a.get("type") == "url_citation" and a.get("url"):
                    url = _clean_url(a["url"])
                    if url not in seen:
                        seen.add(url)
                        sources.append({"title": (a.get("title") or urlsplit(url).netloc)[:120], "url": url})
    summary = _strip_inline_links(" ".join(texts))
    if not summary:
        return None
    result = {"summary": summary[:2000], "sources": sources[:5]}
    _cache[key] = result
    return result
