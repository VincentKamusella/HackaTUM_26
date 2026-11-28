from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.deps import get_course_role, is_staff_role
from app.core.events import Client, hub
from app.core.security import decode_token
from app.database.connection import SessionLocal
from app.models import User

router = APIRouter()

# Handlers for client -> server messages, registered by feature modules (e.g. live confusion signal).
HANDLERS: dict = {}


@router.websocket("/ws/courses/{course_id}")
async def course_socket(ws: WebSocket, course_id: int, token: str = ""):
    user_id = decode_token(token)
    async with SessionLocal() as db:
        user = await db.get(User, user_id) if user_id else None
        role = await get_course_role(db, user, course_id) if user else None
    if role is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    client = Client(ws=ws, user_id=user.id, staff=is_staff_role(role))
    hub.add(course_id, client)
    await hub.broadcast(course_id, "presence", {"online": hub.online(course_id)}, staff_only=True)
    try:
        while True:
            message = await ws.receive_json()
            handler = HANDLERS.get(message.get("type"))
            if handler:
                await handler(course_id, client, message)
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        hub.remove(course_id, client)
        await hub.broadcast(course_id, "presence", {"online": hub.online(course_id)}, staff_only=True)
