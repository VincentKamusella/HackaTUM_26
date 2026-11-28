"""Exam practice folders.

Course folders (owner_id None): staff create, fill and share them; students see a course folder only when it
and every parent are visible, and only published materials inside it. Private folders (owner_id = student):
only their owner sees them, staff never do. Private uploads are stored outside the course knowledge base.
"""

import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.api.routes.documents import user_from_header_or_query
from app.models import Course, Document, DocumentKind, Material, MaterialStatus, User
from app.models.practice_folder import PracticeFolder, PracticeItem, StudentFile
from app.services.document_processor import SUPPORTED_SUFFIXES, storage_root, store_and_ingest

router = APIRouter(tags=["exam practice folders"])

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
PRIVATE_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: int | None = None
    scope: Literal["course", "mine"] = "mine"
    visible: bool = False


class FolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    visible: bool | None = None
    parent_id: int | None = None
    move: bool = False  # parent_id is only applied when move is true (null moves to the top level)


class ItemIn(BaseModel):
    kind: Literal["document", "material"]
    ref_id: int


# --- access -------------------------------------------------------------------------------------------------


async def _is_staff(db: AsyncSession, user: User, course_id: int) -> bool:
    return is_staff_role(await get_course_role(db, user, course_id) or "")


async def _folder(db: AsyncSession, user: User, folder_id: int, *, write: bool = False) -> PracticeFolder:
    """Course folders: anyone enrolled may read a visible one, staff may write. Private: only the owner."""
    folder = await db.get(PracticeFolder, folder_id)
    if not folder:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
    await course_access(db, user, folder.course_id)
    if folder.owner_id is not None:
        if folder.owner_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
        return folder
    staff = await _is_staff(db, user, folder.course_id)
    if write and not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only lecturers and tutors can change course folders")
    if not staff and folder.id not in await _shown_ids(db, folder.course_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")
    return folder


async def _shown_ids(db: AsyncSession, course_id: int) -> set[int]:
    """Course folders students can see: visible, with every parent visible."""
    rows = (
        await db.scalars(
            select(PracticeFolder).where(PracticeFolder.course_id == course_id, PracticeFolder.owner_id.is_(None))
        )
    ).all()
    by_id = {f.id: f for f in rows}

    def shown(f: PracticeFolder, depth: int = 0) -> bool:
        if not f.visible or depth > 50:
            return False
        return f.parent_id is None or (f.parent_id in by_id and shown(by_id[f.parent_id], depth + 1))

    return {f.id for f in rows if shown(f)}


async def _subtree(db: AsyncSession, folder: PracticeFolder) -> list[int]:
    ids, frontier = [folder.id], [folder.id]
    while frontier:
        frontier = list(
            (await db.scalars(select(PracticeFolder.id).where(PracticeFolder.parent_id.in_(frontier)))).all()
        )
        ids += frontier
    return ids


# --- tree ---------------------------------------------------------------------------------------------------


async def _items(db: AsyncSession, folder_ids: list[int], *, staff: bool, user_id: int) -> dict[int, list[dict]]:
    if not folder_ids:
        return {}
    items = (
        await db.scalars(
            select(PracticeItem).where(PracticeItem.folder_id.in_(folder_ids)).order_by(PracticeItem.id)
        )
    ).all()
    ids = {kind: [i.ref_id for i in items if i.kind == kind] for kind in ("document", "material", "file")}
    docs = {d.id: d for d in (await db.scalars(select(Document).where(Document.id.in_(ids["document"])))).all()}
    mats = {m.id: m for m in (await db.scalars(select(Material).where(Material.id.in_(ids["material"])))).all()}
    files = {
        f.id: f
        for f in (
            await db.scalars(
                select(StudentFile).where(StudentFile.id.in_(ids["file"]), StudentFile.owner_id == user_id)
            )
        ).all()
    }
    out: dict[int, list[dict]] = {}
    for item in items:
        base = {"id": item.id, "kind": item.kind, "ref_id": item.ref_id}
        if item.kind == "document" and item.ref_id in docs:
            d = docs[item.ref_id]
            if not staff and not d.visible_to_students:
                continue
            entry = {
                **base,
                "title": d.title,
                "doc_kind": d.kind,
                "status": d.status,
                "renderable": d.filename.lower().endswith(".pdf"),
                "in_knowledge_base": d.in_knowledge_base,
                "visible_to_students": d.visible_to_students,
                "is_homework": d.is_homework,
            }
        elif item.kind == "material" and item.ref_id in mats:
            m = mats[item.ref_id]
            if not staff and m.status != MaterialStatus.published:
                continue
            entry = {**base, "title": m.title, "material_kind": m.kind, "status": m.status}
        elif item.kind == "file" and item.ref_id in files:
            f = files[item.ref_id]
            entry = {**base, "title": f.title, "mime": f.mime, "filename": f.filename}
        else:
            continue  # the referenced document, material or file is gone
        out.setdefault(item.folder_id, []).append(entry)
    return out


def _folder_out(f: PracticeFolder, items: dict[int, list[dict]], shown: set[int] | None = None) -> dict:
    return {
        "id": f.id,
        "parent_id": f.parent_id,
        "name": f.name,
        "visible": f.visible,
        "shown": f.id in shown if shown is not None else True,
        "private": f.owner_id is not None,
        "items": items.get(f.id, []),
    }


@router.get("/courses/{course_id}/practice-folders")
async def tree(course_id: int, user: CurrentUser, db: DB):
    """Course folders (all for staff, the shared ones for students) and the caller's private folders."""
    await course_access(db, user, course_id)
    staff = await _is_staff(db, user, course_id)
    shown = await _shown_ids(db, course_id)
    course_rows = (
        await db.scalars(
            select(PracticeFolder)
            .where(PracticeFolder.course_id == course_id, PracticeFolder.owner_id.is_(None))
            .order_by(PracticeFolder.order, PracticeFolder.name)
        )
    ).all()
    if not staff:
        course_rows = [f for f in course_rows if f.id in shown]
    mine = (
        await db.scalars(
            select(PracticeFolder)
            .where(PracticeFolder.course_id == course_id, PracticeFolder.owner_id == user.id)
            .order_by(PracticeFolder.order, PracticeFolder.name)
        )
    ).all()
    items = await _items(db, [f.id for f in [*course_rows, *mine]], staff=staff, user_id=user.id)
    return {
        "staff": staff,
        "course": [_folder_out(f, items, shown) for f in course_rows],
        "mine": [_folder_out(f, items) for f in mine],
    }


@router.post("/courses/{course_id}/practice-folders", status_code=201)
async def create_folder(course_id: int, body: FolderIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id, staff=body.scope == "course")
    owner_id = None if body.scope == "course" else user.id
    if body.parent_id is not None:
        parent = await _folder(db, user, body.parent_id, write=True)
        if parent.course_id != course_id or parent.owner_id != owner_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The parent folder belongs somewhere else")
    folder = PracticeFolder(
        course_id=course_id,
        parent_id=body.parent_id,
        owner_id=owner_id,
        name=body.name.strip(),
        visible=body.visible if owner_id is None else False,
    )
    db.add(folder)
    await db.commit()
    return _folder_out(folder, {}, await _shown_ids(db, course_id))


@router.patch("/practice-folders/{folder_id}")
async def update_folder(folder_id: int, body: FolderUpdate, user: CurrentUser, db: DB):
    folder = await _folder(db, user, folder_id, write=True)
    if body.name is not None:
        folder.name = body.name.strip()
    if body.visible is not None and folder.owner_id is None:
        folder.visible = body.visible
    if body.move:
        if body.parent_id is not None:
            parent = await _folder(db, user, body.parent_id, write=True)
            if parent.course_id != folder.course_id or parent.owner_id != folder.owner_id:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "The target folder belongs somewhere else")
            if parent.id in await _subtree(db, folder):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "A folder cannot move into itself")
        folder.parent_id = body.parent_id
    await db.commit()
    return _folder_out(folder, {}, await _shown_ids(db, folder.course_id))


@router.delete("/practice-folders/{folder_id}", status_code=204)
async def delete_folder(folder_id: int, user: CurrentUser, db: DB):
    """Deletes the folder with its subfolders. Course documents and materials stay; private files go."""
    folder = await _folder(db, user, folder_id, write=True)
    ids = await _subtree(db, folder)
    file_ids = (
        await db.scalars(select(PracticeItem.ref_id).where(PracticeItem.folder_id.in_(ids), PracticeItem.kind == "file"))
    ).all()
    for f in (await db.scalars(select(StudentFile).where(StudentFile.id.in_(file_ids)))).all():
        Path(f.path).unlink(missing_ok=True)
        await db.delete(f)
    await db.delete(folder)  # subfolders and items cascade
    await db.commit()


# --- items --------------------------------------------------------------------------------------------------


@router.post("/practice-folders/{folder_id}/items", status_code=201)
async def add_item(folder_id: int, body: ItemIn, user: CurrentUser, db: DB):
    """Staff: file an existing course document or material into a course folder."""
    folder = await _folder(db, user, folder_id, write=True)
    if folder.owner_id is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Private folders only hold your own uploads")
    target = await db.get(Document if body.kind == "document" else Material, body.ref_id)
    if not target or target.course_id != folder.course_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{body.kind.capitalize()} not found")
    exists = await db.scalar(
        select(PracticeItem.id).where(
            PracticeItem.folder_id == folder.id, PracticeItem.kind == body.kind, PracticeItem.ref_id == body.ref_id
        )
    )
    if not exists:
        db.add(PracticeItem(folder_id=folder.id, kind=body.kind, ref_id=body.ref_id))
        await db.commit()
    return {"ok": True}


@router.delete("/practice-folders/{folder_id}/items/{item_id}", status_code=204)
async def remove_item(folder_id: int, item_id: int, user: CurrentUser, db: DB):
    """Removes the entry. A private file is deleted with it; course documents and materials stay."""
    folder = await _folder(db, user, folder_id, write=True)
    item = await db.get(PracticeItem, item_id)
    if not item or item.folder_id != folder.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found")
    if item.kind == "file":
        f = await db.get(StudentFile, item.ref_id)
        if f and f.owner_id == user.id:
            Path(f.path).unlink(missing_ok=True)
            await db.delete(f)
    await db.delete(item)
    await db.commit()


@router.post("/practice-folders/{folder_id}/upload", status_code=201)
async def upload(
    folder_id: int,
    user: CurrentUser,
    db: DB,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()] = "",
    kind: Annotated[DocumentKind, Form()] = DocumentKind.exam,
    lecture_number: Annotated[int | None, Form()] = None,
    is_homework: Annotated[bool, Form()] = False,
    in_knowledge_base: Annotated[bool, Form()] = True,
    visible_to_students: Annotated[bool, Form()] = True,
):
    """Course folder: the file becomes a course document (an old exam is split into practice tasks).
    Private folder: the file is only stored for its owner."""
    folder = await _folder(db, user, folder_id, write=True)
    suffix = Path(file.filename or "").suffix.lower()
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max. 200 MB)")
    if folder.owner_id is None:
        if suffix not in SUPPORTED_SUFFIXES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Format {suffix or '?'} not supported (PDF, PPTX, TXT, MD)")
        course = await db.get(Course, folder.course_id)
        document = await store_and_ingest(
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
        db.add(PracticeItem(folder_id=folder.id, kind="document", ref_id=document.id))
        await db.commit()
        return {"kind": "document", "ref_id": document.id, "status": document.status, "error": document.error}
    if suffix not in PRIVATE_TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Format {suffix or '?'} not supported (PDF, images, TXT, MD)")
    target_dir = storage_root() / "private" / str(folder.course_id) / str(user.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name.replace(" ", "_")
    path = target_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    path.write_bytes(data)
    record = StudentFile(
        course_id=folder.course_id,
        owner_id=user.id,
        title=title.strip() or Path(file.filename).stem,
        filename=safe_name,
        path=str(path),
        mime=PRIVATE_TYPES[suffix],
    )
    db.add(record)
    await db.flush()
    db.add(PracticeItem(folder_id=folder.id, kind="file", ref_id=record.id))
    await db.commit()
    return {"kind": "file", "ref_id": record.id}


@router.get("/student-files/{file_id}/file")
async def student_file(file_id: int, db: DB, user: Annotated[User, Depends(user_from_header_or_query)]):
    record = await db.get(StudentFile, file_id)
    if not record or record.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return FileResponse(
        record.path, media_type=record.mime or None, filename=record.filename, content_disposition_type="inline"
    )
