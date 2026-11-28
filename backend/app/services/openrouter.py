"""OpenRouter backend (OpenAI-compatible Chat Completions) for agents whose model is set to `openrouter:<model>`.

Same contract as `bedrock.converse_structured`: optional tool-use loop, JSON-schema output validated with
Pydantic, schema in the prompt if the model rejects `response_format`, and None on any failure so the
caller's offline policy takes over. Needs `OPENROUTER_API_KEY`.
"""

import json
import logging
from collections.abc import Awaitable, Callable

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.services.bedrock import parse_json, strict_schema

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
_prompt_schema_models: set[str] = set()


def _part(block: dict, index: int) -> dict:
    """Anthropic-style content block (text, base64 image or PDF document) -> Chat Completions content part."""
    if block.get("type") == "text":
        return {"type": "text", "text": block["text"]}
    source = block["source"]
    url = f"data:{source['media_type']};base64,{source['data']}"
    if block.get("type") == "document":
        return {"type": "file", "file": {"filename": f"document-{index}.pdf", "file_data": url}}
    return {"type": "image_url", "image_url": {"url": url}}


def user_message(prompt: str | list[dict], images: list[dict] | None = None) -> dict:
    if isinstance(prompt, str) and not images:
        return {"role": "user", "content": prompt}
    blocks = [*(images or []), *(prompt if isinstance(prompt, list) else [{"type": "text", "text": prompt}])]
    return {"role": "user", "content": [_part(b, i) for i, b in enumerate(blocks, 1)]}


def _tool(tool) -> dict:
    schema = {k: v for k, v in tool.input_model.model_json_schema().items() if k != "title"}
    return {"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": schema}}


def _body(
    model: str, system: str, messages: list, schema: type[BaseModel], effort: str | None, max_tokens: int
) -> dict:
    if model in _prompt_schema_models:
        system = (
            f"{system}\n\nReply with one JSON object only, no prose and no code fences, matching this JSON schema:\n"
            f"{json.dumps(strict_schema(schema))}"
        )
    body: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, *messages],
    }
    if model not in _prompt_schema_models:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "strict": True, "schema": strict_schema(schema)},
        }
    if effort in ("low", "medium", "high"):
        body["reasoning"] = {"effort": effort}
    return body


async def chat_structured[T: BaseModel](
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
    label = label or schema.__name__
    key = get_settings().openrouter_api_key
    if not key:
        return None
    headers = {"Authorization": f"Bearer {key}", "X-Title": "LernLoop"}
    async with httpx.AsyncClient(timeout=300) as http:
        for attempt in range(2):  # second attempt only if the model rejects response_format
            convo = list(messages)
            try:
                for step in range(max_steps + 1):
                    body = _body(model, system, convo, schema, effort, max_tokens)
                    if tools:
                        body["tools"], body["tool_choice"] = [_tool(t) for t in tools], "auto"
                    response = await http.post(URL, headers=headers, json=body)
                    data = response.json()
                    if response.status_code >= 400 or "error" in data:
                        error = data.get("error", {})
                        message = str(error.get("message", response.text))
                        if attempt == 0 and response.status_code == 400 and "response_format" in message.lower():
                            log.info("%s rejects response_format; using schema-in-prompt", model)
                            _prompt_schema_models.add(model)
                            break
                        log.warning("%s: OpenRouter error %s for %s: %s", label, response.status_code, model, message)
                        return None
                    choice = data["choices"][0]
                    message, finish = choice["message"], choice.get("finish_reason")
                    calls = message.get("tool_calls") or []
                    if calls and on_tool:
                        if step == max_steps:
                            log.warning("%s: %s still calls tools after %d steps", label, model, max_steps)
                            return None
                        convo.append(
                            {"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}
                        )
                        for call in calls:
                            try:
                                args = json.loads(call["function"].get("arguments") or "{}")
                                text = await on_tool(call["function"]["name"], args)
                            except json.JSONDecodeError as exc:
                                text = f"Error: arguments are not valid JSON ({exc})"
                            convo.append({"role": "tool", "tool_call_id": call["id"], "content": text})
                        if step + 1 == max_steps:
                            convo.append(
                                {
                                    "role": "user",
                                    "content": "Tool budget used up. Reply now with the final JSON answer only.",
                                }
                            )
                        continue
                    if finish not in ("stop", "end_turn", None):
                        log.warning("%s: %s stopped with %s", label, model, finish)
                        return None
                    return parse_json(message.get("content") or "", schema)
                else:
                    return None
            except httpx.HTTPError as exc:
                log.warning("%s: OpenRouter not reachable (%s)", label, exc.__class__.__name__)
                return None
            except (ValidationError, ValueError, KeyError):
                log.exception("%s: %s returned output that does not match the schema", label, model)
                return None
    return None
