"""Claude client wrapper.

All AI features call `structured()` and fall back to deterministic offline logic when it
returns None (no API key, API error, refusal). This keeps the demo runnable without a key
and means a flaky network never breaks a user flow.
"""

import logging
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from app.core.config import get_settings

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_client: anthropic.AsyncAnthropic | None = None


def enabled() -> bool:
    return get_settings().llm_enabled


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=120.0, max_retries=2)
    return _client


async def structured(
    system: str,
    prompt: str,
    schema: type[T],
    *,
    effort: str | None = None,
    max_tokens: int = 16000,
    images: list[dict] | None = None,
) -> T | None:
    """One Claude call with a validated structured result, or None if unavailable."""
    if not enabled():
        return None
    settings = get_settings()
    content: list[dict] = [*(images or []), {"type": "text", "text": prompt}]
    try:
        response = await client().beta.messages.parse(
            model=settings.llm_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": effort or settings.llm_effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        log.error("Claude authentication failed; check ANTHROPIC_API_KEY")
        return None
    except anthropic.RateLimitError:
        log.warning("Claude rate limited; using offline fallback")
        return None
    except anthropic.APIStatusError as exc:
        log.warning("Claude API error %s: %s", exc.status_code, exc.message)
        return None
    except anthropic.APIConnectionError:
        log.warning("Claude not reachable; using offline fallback")
        return None
    except ValueError:  # schema validation of the parsed output failed
        log.exception("Claude returned output that does not match %s", schema.__name__)
        return None

    if response.stop_reason == "refusal":
        log.warning("Claude declined request (%s)", getattr(response.stop_details, "category", None))
        return None
    if response.stop_reason == "max_tokens":
        log.warning("Claude hit max_tokens for %s", schema.__name__)
        return None
    return response.parsed_output
