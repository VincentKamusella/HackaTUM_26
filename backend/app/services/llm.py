"""LLM access for every AI feature: provider choice, per-agent models and structured calls.

Providers:
- "bedrock": Amazon Bedrock via boto3 (see `bedrock.py`), with one model per agent role. A role whose model
  is "openrouter:<model>" runs on OpenRouter instead (see `openrouter.py`).
- "anthropic": the Claude API with `ANTHROPIC_API_KEY`, one model for everything.
- None: offline. All AI features call `structured()` (or the harness loop) and fall back to deterministic
  offline logic when it returns None (no credentials, API error, refusal). This keeps the demo runnable
  without a key and means a flaky network never breaks a user flow.
"""

import base64
import logging
import re
from functools import cache
from urllib.parse import unquote

import anthropic
from pydantic import BaseModel

from app.core.config import get_settings
from app.services import bedrock, openrouter

log = logging.getLogger(__name__)

_client: anthropic.AsyncAnthropic | None = None

ROLES = ("tutor", "analyst", "assistant", "research", "default")
ROLE_ALIASES = {
    "chatbot": "tutor",  # the one chatbot, in every mode, runs on TUTOR_MODEL
    "error_analyst": "analyst",
    "grader": "analyst",
    "study_pal_analyst": "analyst",
}  # agents that share a role's model


@cache
def provider() -> str | None:
    settings = get_settings()
    choice = settings.llm_provider.lower()
    if choice == "offline":
        return None
    if choice == "bedrock" or (choice == "auto" and bedrock.has_credentials()):
        return "bedrock"
    if choice in ("anthropic", "auto") and settings.anthropic_enabled:
        return "anthropic"
    return None


def enabled() -> bool:
    return provider() is not None


OPENROUTER = "openrouter:"


def model_for(role: str) -> str:
    """The model an agent role runs on. The Claude API path uses one model for every role."""
    settings = get_settings()
    if provider() != "bedrock":
        return settings.llm_model
    role = ROLE_ALIASES.get(role, role)
    model = getattr(settings, f"{role}_model", None) or settings.default_model
    if model.startswith(OPENROUTER) and not settings.openrouter_api_key:
        log.warning("%s model %s needs OPENROUTER_API_KEY; using %s", role, model, settings.default_model)
        return settings.default_model
    return model


async def complete[T: BaseModel](
    role: str,
    system: str,
    prompt: str | list[dict],
    schema: type[T],
    *,
    effort: str | None = None,
    max_tokens: int = 16000,
    images: list[dict] | None = None,
    tools: list | None = None,
    on_tool=None,
    max_steps: int = 0,
    label: str = "",
    on_delta=None,
) -> T | None:
    """Structured call (optionally a tool loop) on the role's Bedrock or OpenRouter model.

    `on_delta(text_so_far)` streams the raw reply where the backend supports it (OpenRouter, no tools);
    elsewhere the caller simply gets the whole result at the end.
    """
    model = model_for(role)
    if model.startswith(OPENROUTER):
        model = model.removeprefix(OPENROUTER)
        return await openrouter.chat_structured(
            model, system, [openrouter.user_message(prompt, images, model)], schema, effort=effort,
            max_tokens=max_tokens, tools=tools, on_tool=on_tool, max_steps=max_steps, label=label or role,
            on_delta=on_delta,
        )
    return await bedrock.converse_structured(
        model, system, [bedrock.user_message(prompt, images, model)], schema, effort=effort,
        max_tokens=max_tokens, tools=tools, on_tool=on_tool, max_steps=max_steps, label=label or role,
    )


def models() -> dict[str, str]:
    return {role: model_for(role) for role in ROLES} if enabled() else {}


AWS_KEY_PREFIX = "aws-external-anthropic-api-key-"


def aws_region_from_key(key: str) -> str:
    """A Claude Platform on AWS short-term key is a presigned URL; its credential scope names the region."""
    try:
        body = key[len(AWS_KEY_PREFIX) :]
        url = unquote(base64.b64decode(body + "=" * (-len(body) % 4)).decode())
        match = re.search(r"X-Amz-Credential=[^/&]+/\d{8}/([a-z0-9-]+)/", url)
        return match.group(1) if match else ""
    except (ValueError, UnicodeDecodeError):
        return ""


def client() -> anthropic.AsyncAnthropic:
    """First-party client, or the Claude Platform on AWS client for an AWS short-term key (same API surface)."""
    global _client
    if _client is None:
        settings = get_settings()
        key = settings.anthropic_api_key.strip()
        if key.startswith(AWS_KEY_PREFIX):
            _client = anthropic.AsyncAnthropicAWS(
                api_key=key,
                aws_region=settings.aws_region or aws_region_from_key(key),
                workspace_id=settings.anthropic_aws_workspace_id or None,
                timeout=120.0,
                max_retries=2,
            )
        else:
            _client = anthropic.AsyncAnthropic(api_key=key, timeout=120.0, max_retries=2)
    return _client


async def structured[T: BaseModel](
    system: str,
    prompt: str,
    schema: type[T],
    *,
    role: str = "default",
    effort: str | None = None,
    max_tokens: int = 16000,
    images: list[dict] | None = None,
) -> T | None:
    """One model call with a validated structured result, or None if unavailable."""
    if not enabled():
        return None
    settings = get_settings()
    if provider() == "bedrock":
        return await complete(
            role, system, prompt, schema, effort=effort or settings.llm_effort, max_tokens=max_tokens, images=images
        )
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
