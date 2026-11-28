from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import DB, CurrentUser, course_access
from app.api.routes import ws
from app.database.connection import SessionLocal
from app.services.live_service import live_state, record_signal

router = APIRouter(prefix="/courses/{course_id}/live", tags=["live"])


class SignalIn(BaseModel):
    document_id: int | None = None
    page: int | None = None


@router.post("/confusion")
async def confusion(course_id: int, body: SignalIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    accepted = await record_signal(db, course_id, user.id, body.document_id, body.page)
    return {"accepted": accepted}


@router.get("")
async def state(course_id: int, user: CurrentUser, db: DB, minutes: int = 30):
    await course_access(db, user, course_id, staff=True)
    return await live_state(db, course_id, minutes=max(5, min(minutes, 180)))


async def _ws_confusion(course_id: int, client, message: dict) -> None:
    async with SessionLocal() as db:
        accepted = await record_signal(db, course_id, client.user_id, message.get("document_id"), message.get("page"))
    await client.ws.send_json({"event": "confusion.ack", "data": {"accepted": accepted}})


ws.HANDLERS["confusion"] = _ws_confusion
