"""Amazon Bedrock backend (boto3 Converse API) for every model the agents use.

Converse gives one request shape for Claude and OpenAI models on Bedrock: system prompt, messages,
client-side tools and a JSON-schema output format. The structured result is validated with Pydantic.
If a model rejects the native output format, the schema goes into the system prompt instead (remembered
per model). Any failure returns None so the caller's offline policy takes over.

Credentials come from the default boto3 chain: a Bedrock API key (`AWS_BEARER_TOKEN_BEDROCK`),
`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`, an AWS profile or a role.
"""

import asyncio
import base64
import copy
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings

log = logging.getLogger(__name__)

_client = None
_prompt_schema_models: set[str] = set()  # models that rejected the native JSON-schema output format

# Keywords Pydantic emits that strict JSON-schema modes reject; Pydantic still enforces them on the result.
_DROP_KEYS = {
    "default",
    "title",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minItems",
    "maxItems",
    "pattern",
    "format",
    "uniqueItems",
    "examples",
}


def has_credentials() -> bool:
    """A Bedrock API key (bearer token) or any SigV4 credentials boto3 can find."""
    if os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip():
        return True  # boto3 uses it for bedrock-runtime, but get_credentials() does not report it
    try:
        return boto3.Session().get_credentials() is not None
    except BotoCoreError:
        return False


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-runtime",
            region_name=get_settings().aws_region or "eu-west-1",
            config=Config(read_timeout=300, connect_timeout=10, retries={"max_attempts": 3, "mode": "adaptive"}),
        )
    return _client


def is_anthropic(model: str) -> bool:
    return "anthropic." in model


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema in the strict form Claude and OpenAI structured outputs both accept."""

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return {"$ref": node["$ref"]}
        if "allOf" in node and len(node["allOf"]) == 1:
            return fix(node["allOf"][0])
        out = {k: fix(v) for k, v in node.items() if k not in _DROP_KEYS and k not in ("properties", "$defs")}
        for mapping in ("properties", "$defs"):  # names here are field/model names, not schema keywords
            if mapping in node:
                out[mapping] = {name: fix(sub) for name, sub in node[mapping].items()}
        if out.get("type") == "object" and "properties" in out:
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        return out

    return fix(copy.deepcopy(model.model_json_schema()))


def _tool_spec(tool) -> dict:
    schema = {k: v for k, v in tool.input_model.model_json_schema().items() if k != "title"}
    return {"toolSpec": {"name": tool.name, "description": tool.description, "inputSchema": {"json": schema}}}


def _block(block: dict, index: int) -> dict:
    """Anthropic-style content block (text, base64 image or PDF document) -> Converse content block."""
    if block.get("type") == "text":
        return {"text": block["text"]}
    source = block["source"]
    data = base64.b64decode(source["data"])
    if block.get("type") == "document":
        return {"document": {"format": "pdf", "name": f"document-{index}", "source": {"bytes": data}}}
    return {"image": {"format": source["media_type"].split("/")[-1], "source": {"bytes": data}}}


def _request(
    model: str, system: str, messages: list, schema: type[BaseModel], effort: str | None, max_tokens: int
) -> dict:
    kwargs: dict = {
        "modelId": model,
        "messages": messages,
        "inferenceConfig": {"maxTokens": max_tokens},
    }
    output_config: dict = {}
    if model in _prompt_schema_models:
        system = (
            f"{system}\n\nReply with one JSON object only, no prose and no code fences, matching this JSON schema:\n"
            f"{json.dumps(strict_schema(schema))}"
        )
    else:
        output_config["textFormat"] = {
            "type": "json_schema",
            "structure": {"jsonSchema": {"name": schema.__name__, "schema": json.dumps(strict_schema(schema))}},
        }
        if not is_anthropic(model):
            kwargs["additionalModelRequestFields"] = {"text": {"format": {"strict": True}}}
    if effort and is_anthropic(model):
        output_config["effort"] = effort
    if output_config:
        kwargs["outputConfig"] = output_config
    kwargs["system"] = [{"text": system}]
    return kwargs


async def _converse(kwargs: dict) -> dict:
    return await asyncio.to_thread(client().converse, **kwargs)


def _rejects_output_format(exc: ClientError) -> bool:
    message = str(exc).lower()
    return exc.response.get("Error", {}).get("Code") == "ValidationException" and any(
        word in message for word in ("outputconfig", "textformat", "json_schema", "structured", "strict", "text.format")
    )


def parse_json[T: BaseModel](text: str, schema: type[T]) -> T:
    """Validate a model's JSON reply (tolerates code fences and surrounding prose)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    return schema.model_validate_json(text[start : end + 1] if start >= 0 else text)


def _parse[T: BaseModel](message: dict, schema: type[T]) -> T:
    return parse_json("".join(block.get("text", "") for block in message.get("content", [])), schema)


async def converse_structured[T: BaseModel](
    model: str,
    system: str,
    messages: list,
    schema: type[T],
    *,
    effort: str | None = None,
    max_tokens: int = 16000,
    tools: list | None = None,
    on_tool: Callable[[str, dict], Awaitable[str]] | None = None,
    max_steps: int = 0,
    label: str = "",
) -> T | None:
    """Converse call (optionally a tool-use loop) with a validated structured result, or None."""
    label = label or schema.__name__
    tool_config = {"tools": [_tool_spec(t) for t in tools], "toolChoice": {"auto": {}}} if tools else None
    for attempt in range(2):  # second attempt only if the model rejects the native output format
        convo = list(messages)
        try:
            for step in range(max_steps + 1):
                kwargs = _request(model, system, convo, schema, effort, max_tokens)
                if tool_config:
                    kwargs["toolConfig"] = tool_config
                response = await _converse(kwargs)
                message, stop = response["output"]["message"], response.get("stopReason")
                if stop == "tool_use" and on_tool:
                    if step == max_steps:
                        log.warning("%s: %s still calls tools after %d steps", label, model, max_steps)
                        return None
                    convo.append(message)
                    results: list[dict] = []
                    for block in message["content"]:
                        if "toolUse" in block:
                            use = block["toolUse"]
                            text = await on_tool(use["name"], use.get("input") or {})
                            results.append({"toolResult": {"toolUseId": use["toolUseId"], "content": [{"text": text}]}})
                    if step + 1 == max_steps:
                        results.append({"text": "Tool budget used up. Reply now with the final JSON answer only."})
                    convo.append({"role": "user", "content": results})
                    continue
                if stop not in ("end_turn", "stop_sequence"):
                    log.warning("%s: %s stopped with %s", label, model, stop)
                    return None
                return _parse(message, schema)
        except ClientError as exc:
            if attempt == 0 and model not in _prompt_schema_models and _rejects_output_format(exc):
                log.info("%s rejects the native output format; using schema-in-prompt", model)
                _prompt_schema_models.add(model)
                continue
            log.warning("%s: Bedrock error for %s: %s", label, model, exc)
        except BotoCoreError as exc:
            log.warning("%s: Bedrock not reachable (%s)", label, exc.__class__.__name__)
        except (ValidationError, ValueError):
            log.exception("%s: %s returned output that does not match the schema", label, model)
        return None
    return None


def user_message(prompt: str | list[dict], images: list[dict] | None = None, model: str = "") -> dict:
    """User turn from a text prompt (or a list of Anthropic-style content blocks) plus attachments.

    A text block marked `cache_control` (the fixed course material) gets a cache point after it for Claude
    models, so the next question reuses the cached prefix.
    """
    blocks = [*(images or []), *(prompt if isinstance(prompt, list) else [{"type": "text", "text": prompt}])]
    content = []
    for i, b in enumerate(blocks, 1):
        content.append(_block(b, i))
        if b.get("cache_control") and is_anthropic(model):
            content.append({"cachePoint": {"type": "default"}})
    return {"role": "user", "content": content}
