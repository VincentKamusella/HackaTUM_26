"""Amazon Bedrock backend: per-agent model routing, strict schemas and the Converse tool loop (no network)."""

import json

from botocore.exceptions import ClientError
from pydantic import BaseModel
from sqlalchemy import select

from app.agents import harness
from app.agents.harness import AgentSpec, RunContext
from app.agents.tools import SEARCH_LECTURE
from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models import Course
from app.services import bedrock, llm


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
    assert llm.model_for("research") == settings.research_model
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
