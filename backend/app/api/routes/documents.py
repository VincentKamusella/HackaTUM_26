from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.security import decode_token
from app.models import Chunk, Course, Document, DocumentKind, User
from app.schemas import DocumentDetail, DocumentOut, DocumentPage, DocumentUpdate
from app.services.document_processor import (
    SUPPORTED_SUFFIXES,
    refresh_style_profile,
    render_page_png,
    storage_root,
    store_and_ingest,
)

router = APIRouter(tags=["documents"])
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


async def user_from_header_or_query(db: DB, token: Annotated[str | None, Query()] = None) -> User:
    """<img> and download links cannot send headers, so also accept ?token=."""
    user_id = decode_token(token) if token else None
    user = await db.get(User, user_id) if user_id else None
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return user


async def _document(db, user, document_id: int, *, staff: bool = False) -> Document:
    document = await db.get(Document, document_id)
    if not document:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    await course_access(db, user, document.course_id, staff=staff)
    if not document.visible_to_students and not is_staff_role(await get_course_role(db, user, document.course_id) or ""):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")  # hidden from students
    return document


@router.post("/courses/{course_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    course_id: int,
    user: CurrentUser,
    db: DB,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    kind: Annotated[DocumentKind, Form()] = DocumentKind.slides,
    lecture_number: Annotated[int | None, Form()] = None,
    is_homework: Annotated[bool, Form()] = False,
    in_knowledge_base: Annotated[bool, Form()] = True,
    visible_to_students: Annotated[bool, Form()] = True,
):
    course = await course_access(db, user, course_id, staff=True)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Format {suffix or '?'} not supported (PDF, PPTX, TXT, MD)")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max. 200 MB)")
    return await store_and_ingest(
        db,
        course,
        filename=file.filename,
        data=data,
        title=title,
        kind=kind,
        lecture_number=lecture_number,
        is_homework=is_homework,
        uploaded_by=user.id,
        in_knowledge_base=in_knowledge_base,
        visible_to_students=visible_to_students,
    )


@router.get("/courses/{course_id}/documents", response_model=list[DocumentOut])
async def list_documents(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    stmt = select(Document).where(Document.course_id == course_id)
    if not is_staff_role(await get_course_role(db, user, course_id) or ""):
        stmt = stmt.where(Document.visible_to_students.is_(True))
    rows = await db.scalars(stmt.order_by(Document.lecture_number.nulls_last(), Document.id))
    return rows.all()


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(document_id: int, user: CurrentUser, db: DB):
    document = await _document(db, user, document_id)
    chunks = await db.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.page, Chunk.chunk_index)
    )
    pages: dict[int, dict] = {}
    for chunk in chunks:
        page = pages.setdefault(chunk.page, {"page": chunk.page, "heading": chunk.heading, "text": ""})
        page["text"] = f"{page['text']}\n{chunk.text}".strip() if chunk.chunk_index else chunk.text
    detail = DocumentDetail.model_validate(document)
    detail.pages = [DocumentPage(**page) for page in pages.values()]
    detail.renderable = document.filename.lower().endswith(".pdf")
    return detail


@router.patch("/documents/{document_id}", response_model=DocumentOut)
async def update_document(document_id: int, body: DocumentUpdate, user: CurrentUser, db: DB):
    document = await _document(db, user, document_id, staff=True)
    changes = body.model_dump(exclude_unset=True)
    kb_changed = "in_knowledge_base" in changes and changes["in_knowledge_base"] != document.in_knowledge_base
    for key, value in changes.items():
        setattr(document, key, value)
    await db.commit()
    if kb_changed and document.kind in ("slides", "script"):
        await refresh_style_profile(db, await db.get(Course, document.course_id))  # learn only from the knowledge base
    return document


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: int, user: CurrentUser, db: DB):
    document = await _document(db, user, document_id, staff=True)
    Path(document.path).unlink(missing_ok=True)
    await db.delete(document)
    await db.commit()


@router.get("/documents/{document_id}/file")
async def download_document(document_id: int, db: DB, user: Annotated[User, Depends(user_from_header_or_query)]):
    document = await _document(db, user, document_id)
    return FileResponse(document.path, filename=document.filename)


@router.get("/documents/{document_id}/pages/{page}.png")
async def page_image(document_id: int, page: int, db: DB, user: Annotated[User, Depends(user_from_header_or_query)]):
    document = await _document(db, user, document_id)
    if not document.filename.lower().endswith(".pdf"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Only PDF pages can be rendered")
    try:
        png = render_page_png(Path(document.path), page, storage_root() / "cache" / str(document.id))
    except IndexError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Page does not exist") from exc
    return FileResponse(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
