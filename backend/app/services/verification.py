"""Checking a tutor answer against its course sources, in the background.

The student sees the answer as soon as it is written; the check (a second model reads the cited pages) runs
afterwards and updates the message: meta.verification, and the corrected text if a cited statement was not backed.
The frontend shows "Checking…" meanwhile and gets the result by WebSocket (or by polling the message).
Offline, the lexical check is instant and runs inline instead.
"""

import asyncio
import logging

from pydantic import BaseModel, Field

from app.agents.tools import source_block
from app.core.events import hub
from app.models import TutorMessage
from app.services import llm
from app.services.rag_service import Hit

log = logging.getLogger(__name__)

pending: set[asyncio.Task] = set()  # running checks (tests await them)

SYSTEM = (
    "You are a strict fact checker. The answer mixes statements that cite a course source such as [S2] with "
    "statements from the tutor's own knowledge, which carry no citation. Check only the cited statements: "
    "is each one backed by the source it cites? Uncited statements, transitions and questions to the "
    "student are allowed and are not your concern. If a cited statement is not backed, list it and return "
    "corrected_answer: the same answer with only that statement corrected or its citation removed, "
    "everything else unchanged."
)


class Verification(BaseModel):
    supported: bool = Field(description="True if every claim is backed by the sources")
    unsupported_claims: list[str]
    corrected_answer: str = Field(description="Answer with unsupported claims removed; empty if supported")


async def check(pairs: list[tuple[str, Hit]], answer: str) -> dict | None:
    """The model check of the cited statements; None if the model is unavailable."""
    result = await llm.structured(
        SYSTEM, f"SOURCES:\n{source_block(pairs)}\n\nANSWER:\n{answer}", Verification, effort="low"
    )
    return {"method": "llm", **result.model_dump()} if result else None


def schedule(message_id: int, course_id: int, user_id: int, pairs: list[tuple[str, Hit]], answer: str) -> None:
    """Check the stored reply after the request has committed it, then update and notify."""

    async def job() -> None:
        from app.database.connection import SessionLocal

        try:
            verification = await check(pairs, answer)
            async with SessionLocal() as session:
                row = None
                for _ in range(10):  # the request commits the reply right after scheduling
                    row = await session.get(TutorMessage, message_id, with_for_update=True)
                    if row is not None:
                        break
                    await asyncio.sleep(0.3)
                if row is None:  # regenerated or deleted meanwhile
                    return
                meta = {**(row.meta or {}), "verification_pending": False, "verification": verification}
                corrected = verification and not verification["supported"] and verification.get("corrected_answer")
                if corrected and corrected.strip() != row.content.strip():
                    row.content = corrected
                    meta["corrected_after_check"] = True
                row.meta = meta
                content = row.content
                await session.commit()
            await hub.broadcast(
                course_id,
                "tutor.verification",
                {"message_id": message_id, "verification": verification, "content": content,
                 "corrected": bool(meta.get("corrected_after_check"))},
                user_id=user_id,
            )
        except Exception:  # a failed check must never break the chat; the message just stays unchecked
            log.exception("background verification of message %s failed", message_id)

    task = asyncio.get_running_loop().create_task(job())
    pending.add(task)
    task.add_done_callback(pending.discard)
