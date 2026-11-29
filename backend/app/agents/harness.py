"""Agent harness: the one place where every Delta agent runs.

A harness wraps an agent with
- a fixed system prompt and role,
- a whitelist of tools (typed inputs, read-only access scoped to one course and user),
- a step budget for the tool loop,
- guardrails that check (and may repair) the output before anyone sees it,
- an offline policy that produces the same output type deterministically when no model is available,
- a trace (tool calls, guardrail results, engine, duration) stored as an `AgentRun`.

Model path: a manual tool-use loop with a structured final output, on Amazon Bedrock (Converse API,
one model per agent: see `llm.model_for`) or on the Claude Messages API.
Offline path: the agent's own policy calls the same tools through `ctx.call`, so traces look alike.
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import AgentRun, Course
from app.services import llm

log = logging.getLogger(__name__)

PREVIEW_CHARS = 400  # stored in the trace
TOOL_RESULT_CHARS = 8000  # sent back to the model


@dataclass
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    fn: Callable[["RunContext", Any], Awaitable[Any]]

    def schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_model.model_json_schema(),
        }


@dataclass
class GuardrailResult:
    passed: bool
    detail: str = ""
    output: Any = None  # repaired output, if the guardrail fixed something


@dataclass
class Guardrail:
    name: str
    description: str
    check: Callable[["RunContext", Any], Awaitable[GuardrailResult]]


@dataclass
class AgentSpec:
    name: str
    title: str
    purpose: str
    system: str
    tools: list[Tool]
    guardrails: list[Guardrail]
    max_steps: int = 4
    effort: str = "medium"
    offer_tools: bool = True  # False: the tools serve the agent's own code (ctx.call), the model answers from context

    def describe(self) -> dict:
        return {
            "name": self.name,
            "title": self.title,
            "purpose": self.purpose,
            "system": self.system,
            "tools": [{"name": t.name, "description": t.description} for t in self.tools],
            "guardrails": [{"name": g.name, "description": g.description} for g in self.guardrails],
            "max_steps": self.max_steps,
            "effort": self.effort,
            "model": llm.model_for(self.name),
        }


@dataclass
class RunContext:
    """Everything a run may touch. Tools only see this course and (for student agents) this user."""

    db: AsyncSession
    course: Course
    user_id: int | None = None
    spec: AgentSpec | None = None
    steps: list[dict] = field(default_factory=list)
    data: dict = field(default_factory=dict)  # scratch space shared by tools, policy and guardrails

    async def call(self, tool_name: str, **kwargs) -> Any:
        """Invoke a whitelisted tool (used by offline policies and by the model loop)."""
        tool = next((t for t in self.spec.tools if t.name == tool_name), None) if self.spec else None
        if tool is None:
            raise LookupError(f"tool {tool_name} is not available to this agent")
        args = tool.input_model(**kwargs)
        result = await tool.fn(self, args)
        self.steps.append({"tool": tool_name, "input": args.model_dump(), "output": _preview(result)})
        return result


@dataclass
class AgentResult[T]:
    output: T  # the offline policy may return a plain dict where the model output type does not fit
    engine: str  # llm | offline
    status: str  # ok | repaired | blocked
    guardrails: list[dict]
    run_id: int | None


def _preview(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:PREVIEW_CHARS]


async def _tool_result(ctx: RunContext, name: str, args: dict) -> tuple[str, bool]:
    """Run one tool call from the model; errors go back to the model as text."""
    try:
        result = await ctx.call(name, **args)
    except (LookupError, ValidationError) as exc:
        return f"Error: {exc}", True
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    return text[:TOOL_RESULT_CHARS], False


async def _model_loop[T: BaseModel](
    spec: AgentSpec, ctx: RunContext, prompt: str | list[dict], output: type[T]
) -> T | None:
    """Tool-use loop with a structured final answer. Returns None on any failure (offline fallback).

    Without `offer_tools` the model answers in one call from its context (no round trips). A callable in
    `ctx.data["on_delta"]` receives the raw reply as it streams, where the backend supports streaming.
    """
    if not llm.enabled():
        return None
    if llm.provider() == "bedrock":

        async def on_tool(name: str, args: dict) -> str:
            text, _ = await _tool_result(ctx, name, args)
            return text

        return await llm.complete(
            spec.name,
            spec.system,
            prompt,
            output,
            effort=spec.effort,
            tools=spec.tools if spec.offer_tools else None,
            on_tool=on_tool,
            max_steps=spec.max_steps if spec.offer_tools else 0,
            label=spec.name,
            on_delta=ctx.data.get("on_delta"),
        )
    return await _anthropic_loop(spec, ctx, prompt, output)


async def _anthropic_loop[T: BaseModel](
    spec: AgentSpec, ctx: RunContext, prompt: str | list[dict], output: type[T]
) -> T | None:
    """The same loop on the Claude Messages API."""
    settings = get_settings()
    tools = [t.schema() for t in spec.tools] if spec.offer_tools else []
    messages: list[dict] = [{"role": "user", "content": prompt}]
    try:
        for step in range(spec.max_steps + 1):
            last = step == spec.max_steps
            tool_args = {"tools": tools, "tool_choice": {"type": "none" if last else "auto"}} if tools else {}
            response = await llm.client().beta.messages.parse(
                model=settings.llm_model,
                max_tokens=16000,
                system=spec.system,
                messages=messages,
                **tool_args,
                output_format=output,
                output_config={"effort": spec.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            if response.stop_reason == "tool_use" and not last:
                messages.append({"role": "assistant", "content": response.content})
                results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    content, is_error = await _tool_result(ctx, block.name, block.input or {})
                    results.append(
                        {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error}
                    )
                messages.append({"role": "user", "content": results})
                continue
            if response.stop_reason in ("refusal", "max_tokens"):
                log.warning("%s stopped with %s", spec.name, response.stop_reason)
                return None
            return response.parsed_output
    except anthropic.APIError as exc:
        log.warning("%s: Claude unavailable (%s); offline policy takes over", spec.name, exc.__class__.__name__)
    except ValueError:
        log.exception("%s: output did not match %s", spec.name, output.__name__)
    return None


async def run[T: BaseModel](
    spec: AgentSpec,
    ctx: RunContext,
    *,
    task: str,
    prompt: str | list[dict],  # a list of content blocks carries images or PDFs
    output: type[T],
    offline: Callable[[RunContext], Awaitable[T]],
    use_model: bool = True,
    summary: str = "",
) -> AgentResult[T]:
    """Run one agent task inside the harness and store its trace."""
    ctx.spec = spec
    started = time.perf_counter()
    result = await _model_loop(spec, ctx, prompt, output) if use_model else None
    engine = "llm" if result is not None else "offline"
    if result is None:
        result = await offline(ctx)
    ctx.data["engine"] = engine

    checks, status = [], "ok"
    for guardrail in spec.guardrails:
        verdict = await guardrail.check(ctx, result)
        if verdict.output is not None:
            result = verdict.output
            status = "repaired" if status == "ok" else status
        if not verdict.passed and verdict.output is None:
            status = "blocked"
        checks.append({"name": guardrail.name, "passed": verdict.passed, "detail": verdict.detail})

    trace = AgentRun(
        course_id=ctx.course.id,
        agent=spec.name,
        task=task,
        engine=engine,
        status=status,
        steps=ctx.steps,
        guardrails=checks,
        duration_ms=round((time.perf_counter() - started) * 1000),
        summary=summary[:500],
    )
    ctx.db.add(trace)
    await ctx.db.flush()
    return AgentResult(output=result, engine=engine, status=status, guardrails=checks, run_id=trace.id)
