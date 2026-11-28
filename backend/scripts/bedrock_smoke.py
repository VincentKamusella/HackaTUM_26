"""Live check of the Bedrock setup: one structured call per agent model, plus a tool call on the tutor model.

Run inside the backend container after adding AWS credentials to .env:
    docker compose exec backend python -m scripts.bedrock_smoke
"""

import asyncio
import logging

from pydantic import BaseModel

from app.services import bedrock, llm


class Echo(BaseModel):
    answer: str
    confidence: float


class Lookup(BaseModel):
    query: str


class FakeTool:
    name = "search_lecture"
    description = "Search the lecture slides. Always call this once before answering."
    input_model = Lookup


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print("provider:", llm.provider())
    if llm.provider() != "bedrock":
        print("No AWS credentials found (AWS_BEARER_TOKEN_BEDROCK or AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY).")
        return
    for role in ("tutor", "analyst", "assistant", "research", "default"):
        result = await llm.structured("Answer briefly.", "What is 2 + 3?", Echo, role=role, effort="low")
        print(f"{role:9} {llm.model_for(role):35} ->", result or "FAILED (see log above)")

    calls = []

    async def on_tool(name: str, args: dict) -> str:
        calls.append((name, args))
        return "[S1] Slide 9, Lecture 5: Knapsack runs in O(n * W) time."

    result = await bedrock.converse_structured(
        llm.model_for("tutor"),
        "You are a tutor. Use the search tool, then answer from it.",
        [bedrock.user_message("How fast is the knapsack algorithm?")],
        Echo,
        tools=[FakeTool()],
        on_tool=on_tool,
        max_steps=2,
        label="tutor-tools",
    )
    print("tutor tool loop:", "tool called" if calls else "NO tool call", "->", result or "FAILED (see log above)")


if __name__ == "__main__":
    asyncio.run(main())
