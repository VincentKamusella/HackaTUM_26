import asyncio
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Annotated

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError
from sqlalchemy import delete, select

from app.agents import chatbot, study_pal, tutor
from app.api.deps import DB, CurrentUser, course_access
from app.api.routes.documents import user_from_header_or_query
from app.core.ratelimit import rate_limit
from app.models import TutorMessage, User
from app.schemas import SearchHit, StudyPalEnd, StudyPalStart, TutorAsk, TutorMessageOut
from app.services import gap_checks, map_notes, verification
from app.services.document_processor import storage_root
from app.services.rag_service import retrieve

log = logging.getLogger(__name__)
router = APIRouter(prefix="/courses/{course_id}", tags=["chatbot"])
MAX_FILES = 4
MAX_FILE_BYTES = 8 * 1024 * 1024
CHAT_MODES = ("tutor", "study_pal")  # every mode of the one chatbot shares the chats and their history


@router.get("/tutor/modes")
async def modes(course_id: int, user: CurrentUser, db: DB):
    """The chatbot's modes for the selector: label, description, setup fields and options."""
    await course_access(db, user, course_id)
    return chatbot.describe()


@router.post(
    "/tutor/study-pal/start",
    response_model=TutorMessageOut,
    status_code=201,
    dependencies=[rate_limit("study-pal-start", 10)],
)
async def start_study_pal(course_id: int, body: StudyPalStart, user: CurrentUser, db: DB):
    """Switch a chat to Study Pal mode with a topic: Study Pal's opener, or an honest "not in the material"."""
    course = await course_access(db, user, course_id)
    return await study_pal.start(
        db, course, user.id, body.session, body.topic, body.depth, body.language, body.document_id, body.page
    )


@router.post("/tutor/study-pal/end", response_model=TutorMessageOut)
async def end_study_pal(course_id: int, body: StudyPalEnd, user: CurrentUser, db: DB):
    """End the chat's Study Pal segment: the summary arrives as a chat message (meta.summary)."""
    course = await course_access(db, user, course_id)
    try:
        return await study_pal.end(db, course, user.id, body.session)
    except LookupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start Study Pal in this chat first") from exc


@router.post("/tutor/ask", response_model=TutorMessageOut, dependencies=[rate_limit("tutor", 20)])
async def ask_tutor(course_id: int, body: TutorAsk, user: CurrentUser, db: DB):
    return await _ask(db, user, course_id, body, [])


@router.post("/tutor/ask-files", response_model=TutorMessageOut, dependencies=[rate_limit("tutor", 20)])
async def ask_tutor_with_files(
    course_id: int,
    user: CurrentUser,
    db: DB,
    question: Annotated[str, Form()] = "",
    session: Annotated[str, Form()] = "default",
    style: Annotated[str, Form()] = "standard",
    persona: Annotated[str, Form()] = "tutor",
    mode: Annotated[str, Form()] = "tutor",
    files: Annotated[list[UploadFile] | None, File()] = None,
):
    """Ask with photos or PDFs attached (task sheet, own solution, a slide). Files are kept for the chat history."""
    files = [f for f in (files or []) if f.filename]
    if not files and len(question.strip()) < 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type a question or attach a file")
    if len(files) > MAX_FILES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"At most {MAX_FILES} files per message")
    attachments = []
    for f in files:
        media_type = f.content_type or ""
        if media_type not in tutor.ATTACHABLE:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Attach photos (JPEG, PNG, WebP, GIF) or PDFs")
        data = await f.read()
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{f.filename} is larger than 8 MB")
        text = ""
        if media_type == "application/pdf":
            try:
                with pymupdf.open(stream=data, filetype="pdf") as doc:
                    text = "\n".join(page.get_text() for page in doc)[:6000]
            except (RuntimeError, ValueError):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{f.filename} is not a readable PDF") from None
        attachments.append({"name": f.filename[:120], "media_type": media_type, "data": data, "text": text})
    q = question.strip() or "Please look at the attached file and explain it using the lecture."
    try:
        body = TutorAsk(question=q, session=session, mode=mode, style=style, persona=persona)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.errors()[0]["msg"]) from exc
    return await _ask(db, user, course_id, body, attachments)


@router.post("/tutor/ask-stream", dependencies=[rate_limit("tutor", 20)])
async def ask_tutor_stream(course_id: int, body: TutorAsk, user: CurrentUser, db: DB):
    """Like /tutor/ask, but the answer arrives while it is written (server-sent events).

    Events: `delta` {"text": answer so far}, then `done` (the stored message, as /tutor/ask returns it) or
    `error` {"status", "detail"}. The answer check runs afterwards (meta.verification_pending).
    """
    await course_access(db, user, course_id)  # fail fast with a normal HTTP error
    queue: asyncio.Queue = asyncio.Queue()

    async def run() -> None:
        from app.database.connection import SessionLocal

        async def on_text(text: str) -> None:
            await queue.put(("delta", {"text": text}))

        async with SessionLocal() as session:  # the request's session closes before the stream ends
            try:
                reply = await _ask(session, user, course_id, body, [], on_text=on_text)
                await queue.put(("done", TutorMessageOut.model_validate(reply).model_dump(mode="json")))
            except HTTPException as exc:
                await queue.put(("error", {"status": exc.status_code, "detail": exc.detail}))
            except Exception:
                log.exception("streamed tutor answer failed")
                await queue.put(("error", {"status": 500, "detail": "Delia could not answer right now."}))

    task = asyncio.get_running_loop().create_task(run())

    async def events():
        try:
            while True:
                kind, data = await queue.get()
                yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                if kind in ("done", "error"):
                    break
        finally:
            await task

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


async def _ask(db, user, course_id: int, body: TutorAsk, attachments: list[dict], on_text=None):
    course = await course_access(db, user, course_id)
    if body.mode == "study_pal":
        if attachments:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Study Pal works with your explanation, not files")
        try:
            return await study_pal.reply(db, course, user.id, body.session, body.question)
        except LookupError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Start Study Pal in this chat first") from exc
        except PermissionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "This Study Pal session has ended; start a new one") from exc
    history = await chat_history(db, course_id, user.id, body.session)
    stored = [_store(user.id, a) for a in attachments]
    question = TutorMessage(
        course_id=course_id,
        user_id=user.id,
        session=body.session,
        role="user",
        content=body.question,
        meta={"attachments": stored} if stored else {},
    )
    db.add(question)
    await db.flush()
    asked = await gap_checks.pending(db, course_id, user.id, body.session) if not attachments else None
    if asked is not None:  # Delia's check question is open: this message is probably the answer
        feedback = await gap_checks.answer(db, course, user.id, body.session, asked, body.question)
        if feedback is not None:
            feedback.meta = {**feedback.meta, "question_id": question.id, "check_of": asked.id}
            await db.commit()
            return feedback
    reply = await answer_and_add(
        db, user, course, body.session, body.question, body.style, body.persona, attachments, history, on_text
    )
    reply.meta = {**reply.meta, "question_id": question.id}  # lets the chat offer "edit" on the question at once
    await map_notes.after_reply(db, course, user.id, reply, body.question, history)  # tutor chat -> knowledge map
    await db.commit()
    return reply


async def chat_history(db, course_id: int, user_id: int, session: str, before_id: int | None = None) -> list:
    """The last six turns of this chat (before a message, when regenerating)."""
    q = select(TutorMessage).where(
        TutorMessage.course_id == course_id,
        TutorMessage.user_id == user_id,
        TutorMessage.session == session,
        TutorMessage.mode.in_(CHAT_MODES),
    )
    if before_id is not None:
        q = q.where(TutorMessage.id < before_id)
    rows = (await db.scalars(q.order_by(TutorMessage.id.desc()).limit(6))).all()
    return [(m.role, m.content) for m in reversed(rows)]


async def answer_and_add(
    db, user, course, session, question, style, persona, attachments, history, on_text=None
) -> TutorMessage:
    """Ask the tutor agent and add its reply to the session (the caller commits).

    The student gets the answer without waiting for its check: with a model, the check runs in the background
    and updates the message (meta.verification_pending until then).
    """
    result = await tutor.answer(
        db, course, question, user_id=user.id, history=history, style=style, persona=persona, attachments=attachments,
        defer_verification=True, on_text=on_text,
    )
    reply = TutorMessage(
        course_id=course.id,
        user_id=user.id,
        session=session,
        role="assistant",
        content=result["answer"],
        sources=result["sources"],
        meta={
            k: result[k]
            for k in ("covered", "homework_mode", "verification", "engine", "topic", "research_used", "focus", "run_id")
        }
        | {"style": style, "persona": persona}
        | {k: result[k] for k in ("adapted", "learner_level") if result.get(k)}
        | ({"attachments_read": result.get("attachments_read", False)} if attachments else {})
        | ({"verification_pending": True} if result.get("verify_later") else {}),
    )
    db.add(reply)
    await db.flush()
    if result.get("verify_later"):
        pairs, answer = result["verify_later"]
        verification.schedule(reply.id, course.id, user.id, pairs, answer)
    return reply


def load_attachments(user_id: int, stored: list[dict]) -> list[dict]:
    """Stored attachments of a message, read back for regenerating its answer."""
    out = []
    for a in stored or []:
        path = _files_dir(user_id) / a["id"]
        if not path.is_file():
            continue
        data = path.read_bytes()
        text = ""
        if a["type"] == "application/pdf":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                text = "\n".join(page.get_text() for page in doc)[:6000]
        out.append({"name": a["name"], "media_type": a["type"], "data": data, "text": text})
    return out


def delete_files(user_id: int, stored: list[dict]) -> None:
    for a in stored or []:
        if re.fullmatch(r"[0-9a-f]{32}", a.get("id", "")):
            for path in (_files_dir(user_id) / a["id"], _files_dir(user_id) / f"{a['id']}.type"):
                path.unlink(missing_ok=True)


def _files_dir(user_id: int) -> Path:
    return storage_root() / "tutor" / str(user_id)


def _store(user_id: int, a: dict) -> dict:
    """Keep an attached file so the chat history can show it again; only its owner can fetch it."""
    file_id = uuid.uuid4().hex
    folder = _files_dir(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file_id).write_bytes(a["data"])
    (folder / f"{file_id}.type").write_text(a["media_type"])
    return {"id": file_id, "name": a["name"], "type": a["media_type"], "size": len(a["data"])}


@router.get("/tutor/files/{file_id}")
async def tutor_file(course_id: int, file_id: str, user: Annotated[User, Depends(user_from_header_or_query)], db: DB):
    await course_access(db, user, course_id)
    if not re.fullmatch(r"[0-9a-f]{32}", file_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    path = _files_dir(user.id) / file_id
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    media_type = (path.parent / f"{file_id}.type").read_text().strip()
    return FileResponse(path, media_type=media_type)


@router.get("/tutor/history", response_model=list[TutorMessageOut])
async def tutor_history(course_id: int, user: CurrentUser, db: DB, session: str = "default"):
    await course_access(db, user, course_id)
    rows = await db.scalars(
        select(TutorMessage)
        .where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user.id,
            TutorMessage.session == session,
            TutorMessage.mode.in_(CHAT_MODES),
        )
        .order_by(TutorMessage.id)
    )
    return rows.all()


@router.delete("/tutor/history", status_code=204)
async def clear_history(course_id: int, user: CurrentUser, db: DB, session: str = "default"):
    await course_access(db, user, course_id)
    await db.execute(
        delete(TutorMessage).where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user.id,
            TutorMessage.session == session,
            TutorMessage.mode.in_(CHAT_MODES),
        )
    )
    await db.commit()


@router.get("/search", response_model=list[SearchHit])
async def search(course_id: int, user: CurrentUser, db: DB, q: str = Query(min_length=2), k: int = 8):
    """'Where did the professor say that?' – jump to slide/page."""
    await course_access(db, user, course_id)
    hits = await retrieve(db, course_id, q, k=min(k, 20))
    return [
        SearchHit(
            document_id=h.document_id,
            document_title=h.document_title,
            kind=h.kind,
            page=h.page,
            label=h.label,
            heading=h.heading,
            snippet=h.text[:300],
            score=round(h.score, 3),
        )
        for h in hits
    ]
