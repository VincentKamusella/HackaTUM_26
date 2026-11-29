"""AI tutor chat list, like ChatGPT and Claude: chats (rename, pin, archive, move, delete), folders, search,
and per-message actions (feedback, regenerate, edit and resend)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.api.deps import DB, CurrentUser, course_access
from app.api.routes import tutor as tutor_routes
from app.core.ratelimit import rate_limit
from app.models import TutorMessage
from app.models.tutor_chat import TutorChat, TutorFolder
from app.schemas import TutorMessageOut
from app.services import gap_checks, map_notes

router = APIRouter(prefix="/courses/{course_id}/tutor", tags=["tutor chats"])
TITLE_CHARS = 60


def _title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 3].rstrip() + "…"


def _mine(course_id: int, user_id: int):
    return (
        TutorMessage.course_id == course_id,
        TutorMessage.user_id == user_id,
        TutorMessage.mode.in_(tutor_routes.CHAT_MODES),  # one chatbot: every mode lives in the same chats
    )


async def _settings(db, course_id: int, user_id: int) -> dict[str, TutorChat]:
    rows = (
        await db.scalars(select(TutorChat).where(TutorChat.course_id == course_id, TutorChat.user_id == user_id))
    ).all()
    return {r.session: r for r in rows}


async def _setting(db, course_id: int, user_id: int, session: str) -> TutorChat:
    row = await db.scalar(
        select(TutorChat).where(
            TutorChat.course_id == course_id, TutorChat.user_id == user_id, TutorChat.session == session
        )
    )
    if row is None:
        row = TutorChat(course_id=course_id, user_id=user_id, session=session, title="")
        db.add(row)
    return row


async def _own_message(db, course_id: int, user_id: int, message_id: int) -> TutorMessage:
    m = await db.get(TutorMessage, message_id)
    if not m or m.course_id != course_id or m.user_id != user_id or m.mode not in tutor_routes.CHAT_MODES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    return m


# --- chats ------------------------------------------------------------------------------------------------


@router.get("/sessions")
async def list_chats(course_id: int, user: CurrentUser, db: DB, archived: bool = False):
    """The student's chats, newest first. Archived chats only with ?archived=true."""
    await course_access(db, user, course_id)
    rows = (
        await db.execute(
            select(TutorMessage.session, TutorMessage.role, TutorMessage.content, TutorMessage.created_at)
            .where(*_mine(course_id, user.id))
            .order_by(TutorMessage.id)
        )
    ).all()
    settings = await _settings(db, course_id, user.id)
    chats: dict[str, dict] = {}
    for session, role, content, created_at in rows:
        chat = chats.setdefault(session, {"id": session, "title": "", "updated_at": created_at, "messages": 0})
        chat["messages"] += 1
        chat["updated_at"] = max(chat["updated_at"], created_at)
        if not chat["title"] and role == "user":
            chat["title"] = _title(content)
    out = []
    for chat in chats.values():
        s = settings.get(chat["id"])
        if bool(s and s.archived) != archived:
            continue
        chat["title"] = (s.title if s and s.title else chat["title"]) or "New chat"
        chat["pinned"] = bool(s and s.pinned)
        chat["archived"] = bool(s and s.archived)
        chat["folder_id"] = s.folder_id if s else None
        out.append(chat)
    out.sort(key=lambda c: c["updated_at"], reverse=True)
    return out


class ChatPatch(BaseModel):
    title: str | None = Field(None, max_length=120)
    pinned: bool | None = None
    archived: bool | None = None
    folder_id: int | None = None
    clear_folder: bool = False  # folder_id null means "unchanged"; set this to take the chat out of its folder


@router.patch("/sessions/{session}")
async def update_chat(course_id: int, session: str, body: ChatPatch, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    exists = await db.scalar(select(func.count()).where(*_mine(course_id, user.id), TutorMessage.session == session))
    if not exists:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found")
    row = await _setting(db, course_id, user.id, session)
    if body.title is not None:
        row.title = " ".join(body.title.split())[:120]
    if body.pinned is not None:
        row.pinned = body.pinned
    if body.archived is not None:
        row.archived = body.archived
        if body.archived:
            row.pinned = False
    if body.clear_folder:
        row.folder_id = None
    elif body.folder_id is not None:
        folder = await db.get(TutorFolder, body.folder_id)
        if not folder or folder.user_id != user.id or folder.course_id != course_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
        row.folder_id = folder.id
    await db.commit()
    return {"id": session, "title": row.title, "pinned": row.pinned, "archived": row.archived, "folder_id": row.folder_id}


@router.delete("/sessions/{session}", status_code=204)
async def delete_chat(course_id: int, session: str, user: CurrentUser, db: DB):
    """Delete a chat for good: messages, attached files and its settings."""
    await course_access(db, user, course_id)
    msgs = (await db.scalars(select(TutorMessage).where(*_mine(course_id, user.id), TutorMessage.session == session))).all()
    for m in msgs:
        tutor_routes.delete_files(user.id, (m.meta or {}).get("attachments", []))
    await db.execute(delete(TutorMessage).where(*_mine(course_id, user.id), TutorMessage.session == session))
    await db.execute(
        delete(TutorChat).where(TutorChat.course_id == course_id, TutorChat.user_id == user.id, TutorChat.session == session)
    )
    await db.commit()


# --- folders ------------------------------------------------------------------------------------------------


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _folder_out(f: TutorFolder) -> dict:
    return {"id": f.id, "name": f.name, "order": f.order}


@router.get("/folders")
async def list_folders(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    rows = (
        await db.scalars(
            select(TutorFolder)
            .where(TutorFolder.course_id == course_id, TutorFolder.user_id == user.id)
            .order_by(TutorFolder.order, TutorFolder.id)
        )
    ).all()
    return [_folder_out(f) for f in rows]


@router.post("/folders", status_code=201)
async def create_folder(course_id: int, body: FolderIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    count = await db.scalar(
        select(func.count()).where(TutorFolder.course_id == course_id, TutorFolder.user_id == user.id)
    )
    folder = TutorFolder(course_id=course_id, user_id=user.id, name=body.name.strip(), order=count or 0)
    db.add(folder)
    await db.commit()
    return _folder_out(folder)


async def _own_folder(db, course_id: int, user_id: int, folder_id: int) -> TutorFolder:
    folder = await db.get(TutorFolder, folder_id)
    if not folder or folder.user_id != user_id or folder.course_id != course_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
    return folder


@router.patch("/folders/{folder_id}")
async def rename_folder(course_id: int, folder_id: int, body: FolderIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    folder = await _own_folder(db, course_id, user.id, folder_id)
    folder.name = body.name.strip()
    await db.commit()
    return _folder_out(folder)


@router.delete("/folders/{folder_id}", status_code=204)
async def delete_folder(course_id: int, folder_id: int, user: CurrentUser, db: DB, with_chats: bool = False):
    """Delete a folder. Its chats move back to the list, or are deleted too with ?with_chats=true."""
    await course_access(db, user, course_id)
    folder = await _own_folder(db, course_id, user.id, folder_id)
    chats = (await db.scalars(select(TutorChat).where(TutorChat.folder_id == folder.id))).all()
    for chat in chats:
        if with_chats:
            await delete_chat(course_id, chat.session, user, db)
        else:
            chat.folder_id = None
    await db.delete(folder)
    await db.commit()


# --- search -------------------------------------------------------------------------------------------------


@router.get("/search-chats")
async def search_chats(course_id: int, user: CurrentUser, db: DB, q: str = Query(min_length=2, max_length=100)):
    """Chats whose title or messages contain the words, with a snippet around the first match."""
    await course_access(db, user, course_id)
    like = f"%{q.strip()}%"
    rows = (
        await db.execute(
            select(TutorMessage.session, TutorMessage.content, TutorMessage.created_at)
            .where(*_mine(course_id, user.id), TutorMessage.content.ilike(like))
            .order_by(TutorMessage.id.desc())
        )
    ).all()
    settings = await _settings(db, course_id, user.id)
    titled = {s for s, row in settings.items() if row.title and q.lower() in row.title.lower()}
    hits: dict[str, dict] = {}
    for session, content, created_at in rows:
        if session in hits:
            continue
        i = content.lower().find(q.lower())
        start = max(0, i - 40)
        snippet = ("…" if start else "") + " ".join(content[start : i + len(q) + 60].split()) + "…"
        hits[session] = {"id": session, "snippet": snippet, "updated_at": created_at}
    for session in titled - hits.keys():
        hits[session] = {"id": session, "snippet": "", "updated_at": datetime.min}
    chats = {c["id"]: c for c in await list_chats(course_id, user, db, False) + await list_chats(course_id, user, db, True)}
    out = [{**chats[s], "snippet": h["snippet"]} for s, h in hits.items() if s in chats]
    return out[:30]


# --- messages -------------------------------------------------------------------------------------------------


class FeedbackIn(BaseModel):
    value: Literal["up", "down"] | None


@router.patch("/messages/{message_id}/feedback")
async def feedback(course_id: int, message_id: int, body: FeedbackIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    m = await _own_message(db, course_id, user.id, message_id)
    if m.role != "assistant":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only answers can be rated")
    m.meta = {**(m.meta or {}), "feedback": body.value}
    await db.commit()
    return {"id": m.id, "feedback": body.value}


@router.post(
    "/messages/{message_id}/regenerate", response_model=TutorMessageOut, dependencies=[rate_limit("tutor", 20)]
)
async def regenerate(course_id: int, message_id: int, user: CurrentUser, db: DB):
    """Answer the same question again; the old answer is replaced. Only the last answer of a chat."""
    course = await course_access(db, user, course_id)
    m = await _own_message(db, course_id, user.id, message_id)
    if m.role != "assistant":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only answers can be regenerated")
    if m.mode != "tutor":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only Tutor answers can be regenerated")
    later = await db.scalar(
        select(func.count()).where(*_mine(course_id, user.id), TutorMessage.session == m.session, TutorMessage.id > m.id)
    )
    if later:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only the last answer can be regenerated")
    question = await db.scalar(
        select(TutorMessage)
        .where(
            *_mine(course_id, user.id),
            TutorMessage.session == m.session,
            TutorMessage.role == "user",
            TutorMessage.id < m.id,
        )
        .order_by(TutorMessage.id.desc())
        .limit(1)
    )
    if question is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No question to answer again")
    style, persona = (m.meta or {}).get("style", "standard"), (m.meta or {}).get("persona", "tutor")
    await db.delete(m)
    await db.flush()
    history = await tutor_routes.chat_history(db, course_id, user.id, question.session, before_id=question.id)
    attachments = tutor_routes.load_attachments(user.id, (question.meta or {}).get("attachments", []))
    reply = await tutor_routes.answer_and_add(
        db, user, course, question.session, question.content, style, persona, attachments, history
    )
    reply.meta = {**reply.meta, "regenerated": True}
    await map_notes.after_reply(db, course, user.id, reply, question.content, history)
    await db.commit()
    return reply


class MapNoteIn(BaseModel):
    verdict: Literal["right", "wrong"]


@router.post("/messages/{message_id}/map-note")
async def map_note(course_id: int, message_id: int, body: MapNoteIn, user: CurrentUser, db: DB):
    """The student confirms or rejects what the analysing agent filed on the knowledge map after this answer."""
    course = await course_access(db, user, course_id)
    m = await _own_message(db, course_id, user.id, message_id)
    try:
        return await map_notes.decide(db, course, user.id, m, body.verdict)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


class CheckIn(BaseModel):
    action: Literal["accept", "skip"]


@router.post("/messages/{message_id}/gap-check")
async def gap_check(course_id: int, message_id: int, body: CheckIn, user: CurrentUser, db: DB):
    """Answer Delia's offer of a check question. accept: the question is asked and the next chat message answers
    it. skip: the suspicion stays private and may still be confirmed by a second signal."""
    await course_access(db, user, course_id)
    m = await _own_message(db, course_id, user.id, message_id)
    try:
        check = await (gap_checks.accept(m) if body.action == "accept" else gap_checks.skip(m))
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    await db.commit()
    return check


@router.get("/messages/{message_id}", response_model=TutorMessageOut)
async def get_message(course_id: int, message_id: int, user: CurrentUser, db: DB):
    """One message of the signed-in student (the chat re-reads it when the map note arrives late)."""
    await course_access(db, user, course_id)
    return await _own_message(db, course_id, user.id, message_id)


@router.post("/messages/{message_id}/truncate", status_code=204)
async def truncate(course_id: int, message_id: int, user: CurrentUser, db: DB):
    """Edit a question: drop it and everything after it, so the edited version can be sent instead."""
    await course_access(db, user, course_id)
    m = await _own_message(db, course_id, user.id, message_id)
    if m.role != "user":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only questions can be edited")
    later = (
        await db.scalars(
            select(TutorMessage).where(
                *_mine(course_id, user.id), TutorMessage.session == m.session, TutorMessage.id >= m.id
            )
        )
    ).all()
    for row in later:
        await db.delete(row)
    await db.commit()

