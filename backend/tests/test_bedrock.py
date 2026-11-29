"""Model backends: per-agent routing, strict schemas, the Bedrock Converse and OpenRouter tool loops (no network)."""

import json

import httpx
from botocore.exceptions import ClientError
from pydantic import BaseModel
from sqlalchemy import select

from app.agents import harness
from app.agents.harness import AgentSpec, RunContext
from app.agents.tools import SEARCH_LECTURE
from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models import Course
from app.services import bedrock, llm, openrouter

REAL_CLIENT = httpx.AsyncClient


class Item(BaseModel):
    name: str
    note: str | None = None


class Out(BaseModel):
    text: str
    items: list[Item] = []


def use_bedrock(monkeypatch):
    monkeypatch.setattr(llm, "provider", lambda: "bedrock")
    bedrock._prompt_schema_models.clear()


def script(monkeypatch, responses: list):
    """Replace the boto3 call with scripted Converse responses; returns the recorded requests."""
    requests = []

    async def fake(kwargs):
        requests.append(kwargs)
        reply = responses[len(requests) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(bedrock, "_converse", fake)
    return requests


def text_reply(payload: dict) -> dict:
    return {
        "stopReason": "end_turn",
        "output": {"message": {"role": "assistant", "content": [{"text": json.dumps(payload)}]}},
    }


def test_each_agent_has_its_own_bedrock_model(monkeypatch):
    use_bedrock(monkeypatch)
    settings = get_settings()
    assert llm.model_for("tutor") == settings.tutor_model == "global.openai.gpt-6.2-sol"
    assert llm.model_for("analyst") == llm.model_for("assistant") == "eu.anthropic.claude-opus-5-5"
    assert settings.research_model == "openrouter:anthropic/claude-opus-5.5"
    assert llm.model_for("research") == settings.default_model  # no OPENROUTER_API_KEY in tests
    assert llm.model_for("something-else") == settings.default_model


def test_claude_api_provider_uses_one_model(monkeypatch):
    monkeypatch.setattr(llm, "provider", lambda: "anthropic")
    assert llm.model_for("tutor") == llm.model_for("analyst") == get_settings().llm_model


def test_strict_schema_requires_every_field_and_forbids_extras():
    schema = bedrock.strict_schema(Out)
    assert schema["required"] == ["text", "items"] and schema["additionalProperties"] is False
    item = schema["$defs"]["Item"]
    assert item["required"] == ["name", "note"] and item["additionalProperties"] is False
    assert "default" not in json.dumps(schema) and "title" not in json.dumps(schema)


def test_strict_schema_keeps_fields_named_like_schema_keywords():
    class Label(BaseModel):
        title: str
        format: str = "md"
        default: int = 0

    schema = bedrock.strict_schema(Label)
    assert schema["required"] == ["title", "format", "default"]
    assert schema["properties"]["title"] == {"type": "string"}


async def test_structured_call_uses_native_output_format(monkeypatch):
    use_bedrock(monkeypatch)
    requests = script(monkeypatch, [text_reply({"text": "hi", "items": [{"name": "a", "note": None}]})])
    result = await llm.structured("sys", "prompt", Out, role="analyst", effort="low")
    assert result == Out(text="hi", items=[Item(name="a")])
    req = requests[0]
    assert req["modelId"] == "eu.anthropic.claude-opus-5-5"
    assert req["outputConfig"]["textFormat"]["type"] == "json_schema" and req["outputConfig"]["effort"] == "low"
    assert "additionalModelRequestFields" not in req  # strict flag is only for OpenAI models


async def test_openai_model_gets_strict_flag_and_no_effort(monkeypatch):
    use_bedrock(monkeypatch)
    requests = script(monkeypatch, [text_reply({"text": "ok", "items": []})])
    await llm.structured("sys", "prompt", Out, role="tutor", effort="high")
    req = requests[0]
    assert req["modelId"] == "global.openai.gpt-6.2-sol"
    assert req["additionalModelRequestFields"] == {"text": {"format": {"strict": True}}}
    assert "effort" not in req["outputConfig"]


async def test_rejected_output_format_falls_back_to_schema_in_prompt(monkeypatch):
    use_bedrock(monkeypatch)
    rejected = ClientError(
        {"Error": {"Code": "ValidationException", "Message": "outputConfig.textFormat is not supported"}}, "Converse"
    )
    fenced = {"stopReason": "end_turn", "output": {"message": {"content": [{"text": '```json\n{"text": "x"}\n```'}]}}}
    requests = script(monkeypatch, [rejected, fenced])
    assert (await llm.structured("sys", "p", Out, role="tutor")).text == "x"
    assert "textFormat" not in requests[1].get("outputConfig", {}) and "JSON schema" in requests[1]["system"][0]["text"]


async def test_bedrock_errors_return_none(monkeypatch):
    use_bedrock(monkeypatch)
    throttled = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse")
    script(monkeypatch, [throttled])
    assert await llm.structured("sys", "p", Out) is None


async def test_harness_runs_tool_loop_on_the_agents_bedrock_model(monkeypatch):
    use_bedrock(monkeypatch)
    tool_call = {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "role": "assistant",
                "content": [{"toolUse": {"toolUseId": "t1", "name": "search_lecture", "input": {"query": "pivot"}}}],
            }
        },
    }
    requests = script(monkeypatch, [tool_call, text_reply({"text": "done", "items": []})])
    spec = AgentSpec("tutor", "Tutor", "test", "sys", [SEARCH_LECTURE], [], max_steps=2)

    async def never(_):
        raise AssertionError("offline policy must not run")

    async with SessionLocal() as db:
        ctx = RunContext(db=db, course=await db.scalar(select(Course).limit(1)))
        result = await harness.run(spec, ctx, task="t", prompt="p", output=Out, offline=never)
        assert result.engine == "llm" and result.output.text == "done"
        assert all(r["modelId"] == "global.openai.gpt-6.2-sol" for r in requests)
        assert requests[0]["toolConfig"]["tools"][0]["toolSpec"]["name"] == "search_lecture"
        tool_result = requests[1]["messages"][-1]["content"][0]["toolResult"]
        assert tool_result["toolUseId"] == "t1" and "[S1]" in tool_result["content"][0]["text"]
        assert ctx.steps[0]["tool"] == "search_lecture"
        await db.rollback()


def openrouter_role(monkeypatch, role: str, replies: list) -> list:
    """Route `role` to OpenRouter and answer its HTTP calls with scripted Chat Completions replies."""
    use_bedrock(monkeypatch)
    openrouter._prompt_schema_models.clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
    monkeypatch.setattr(settings, f"{role}_model", "openrouter:anthropic/claude-opus-5.5")
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        status, body = replies[len(requests) - 1]
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        openrouter.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handle), **kw)
    )
    return requests


def chat(content: str | None = None, tool_calls: list | None = None, finish: str = "stop") -> tuple[int, dict]:
    message = {"role": "assistant", "content": content, **({"tool_calls": tool_calls} if tool_calls else {})}
    return 200, {"choices": [{"message": message, "finish_reason": finish}]}


async def test_research_agent_runs_tool_loop_on_openrouter(monkeypatch):
    call = {"id": "c1", "type": "function", "function": {"name": "search_lecture", "arguments": '{"query": "pivot"}'}}
    requests = openrouter_role(
        monkeypatch, "research", [chat(tool_calls=[call], finish="tool_calls"), chat('{"text": "note", "items": []}')]
    )
    spec = AgentSpec("research", "Research", "test", "sys", [SEARCH_LECTURE], [], max_steps=2)

    async def never(_):
        raise AssertionError("offline policy must not run")

    async with SessionLocal() as db:
        ctx = RunContext(db=db, course=await db.scalar(select(Course).limit(1)))
        result = await harness.run(spec, ctx, task="t", prompt="p", output=Out, offline=never)
        assert result.engine == "llm" and result.output.text == "note"
        first, second = requests
        assert first["model"] == "anthropic/claude-opus-5.5" and first["messages"][0]["role"] == "system"
        assert first["tools"][0]["function"]["name"] == "search_lecture"
        assert first["response_format"]["json_schema"]["strict"] is True
        tool_msg = second["messages"][-1]
        assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1" and "[S1]" in tool_msg["content"]
        await db.rollback()


async def test_openrouter_falls_back_to_schema_in_prompt_and_reports_errors(monkeypatch):
    rejected = (400, {"error": {"message": "response_format json_schema is not supported by this model"}})
    requests = openrouter_role(monkeypatch, "research", [rejected, chat('Sure: {"text": "x"}')])
    assert (await llm.structured("sys", "p", Out, role="research")).text == "x"
    assert "response_format" not in requests[1] and "JSON schema" in requests[1]["messages"][0]["content"]

    openrouter_role(monkeypatch, "research", [(401, {"error": {"message": "No auth credentials found"}})])
    assert await llm.structured("sys", "p", Out, role="research") is None


def test_course_block_gets_a_cache_marker_only_where_it_works():
    blocks = [
        {"type": "text", "text": "COURSE MATERIAL: ...", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "QUESTION"},
    ]
    claude = bedrock.user_message(blocks, model="eu.anthropic.claude-haiku-5-5")["content"]
    assert claude[1] == {"cachePoint": {"type": "default"}} and len(claude) == 3
    assert len(bedrock.user_message(blocks, model="openai.gpt-oss-120b-1:0")["content"]) == 2
    parts = openrouter.user_message(blocks, model="anthropic/claude-haiku-5.5")["content"]
    assert parts[0]["cache_control"] == {"type": "ephemeral"} and "cache_control" not in parts[1]
    assert "cache_control" not in openrouter.user_message(blocks, model="openai/gpt-6.1-terra")["content"][0]


async def test_openrouter_streams_the_reply(monkeypatch):
    use_bedrock(monkeypatch)
    settings = get_settings()
    monkeypatch.setattr(settings, "openrouter_api_key", "test-key")
    sent = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        chunks = ['{"text": "hel', 'lo", "items"', ": []}"]
        body = (
            ": OPENROUTER PROCESSING\n\n"
            + "".join(
                f"data: {json.dumps({'choices': [{'delta': {'content': c}, 'finish_reason': None}]})}\n\n"
                for c in chunks
            )
            + f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]})}\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(openrouter.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=transport, **kw))
    seen = []

    async def on_delta(text):
        seen.append(text)

    out = await openrouter.chat_structured(
        "openai/gpt-6.1-terra", "sys", [openrouter.user_message("q")], Out, on_delta=on_delta
    )
    assert out == Out(text="hello", items=[]) and sent[0]["stream"] is True
    assert seen == ['{"text": "hel', '{"text": "hello", "items"', '{"text": "hello", "items": []}']
