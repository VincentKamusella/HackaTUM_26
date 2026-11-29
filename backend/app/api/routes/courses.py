import secrets

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, course_access, get_course_role
from app.models import Course, Enrollment, Role
from app.schemas import CourseIn, CourseOut, CourseUpdate, JoinIn, SlideStyleUpdate
from app.services import slide_style

router = APIRouter(prefix="/courses", tags=["courses"])


def _out(course: Course, role: str | None) -> CourseOut:
    out = CourseOut.model_validate(course)
    out.my_role = role
    return out


@router.get("", response_model=list[CourseOut])
async def list_courses(user: CurrentUser, db: DB):
    rows = await db.execute(
        select(Course, Enrollment.role)
        .join(Enrollment, Enrollment.course_id == Course.id)
        .where(Enrollment.user_id == user.id)
        .order_by(Course.id)
    )
    return [_out(course, role) for course, role in rows.all()]


@router.post("", response_model=CourseOut, status_code=201)
async def create_course(body: CourseIn, user: CurrentUser, db: DB):
    if user.role != Role.lecturer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only lecturers can create courses")
    course = Course(**body.model_dump(), owner_id=user.id, join_code=secrets.token_hex(3).upper())
    db.add(course)
    await db.flush()
    db.add(Enrollment(user_id=user.id, course_id=course.id, role=Role.lecturer))
    await db.commit()
    return _out(course, Role.lecturer)


@router.post("/join", response_model=CourseOut)
async def join_course(body: JoinIn, user: CurrentUser, db: DB):
    course = await db.scalar(select(Course).where(Course.join_code == body.join_code.strip().upper()))
    if not course:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid join code")
    role = await get_course_role(db, user, course.id)
    if role is None:
        role = Role.tutor if user.role == Role.tutor else Role.student
        db.add(Enrollment(user_id=user.id, course_id=course.id, role=role))
        await db.commit()
    return _out(course, role)


@router.get("/{course_id}", response_model=CourseOut)
async def get_course(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    return _out(course, await get_course_role(db, user, course_id))


@router.patch("/{course_id}", response_model=CourseOut)
async def update_course(course_id: int, body: CourseUpdate, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(course, key, value)
    await db.commit()
    return _out(course, await get_course_role(db, user, course_id))


@router.get("/{course_id}/slide-style")
async def get_slide_style(course_id: int, user: CurrentUser, db: DB):
    """Staff: choose the one uploaded deck and layout generated slides should follow."""
    course = await course_access(db, user, course_id, staff=True)
    return await slide_style.describe(db, course)


@router.patch("/{course_id}/slide-style")
async def update_slide_style(course_id: int, body: SlideStyleUpdate, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    try:
        return await slide_style.select_source(
            db, course, source_document_id=body.source_document_id, layout_index=body.layout_index
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
