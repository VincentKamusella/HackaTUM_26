"""Shared FastAPI dependencies: DB session, current user, course access checks."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token
from app.database.connection import get_db
from app.models import Course, Enrollment, Role, User

bearer = HTTPBearer(auto_error=False)

DB = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    db: DB, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> User:
    user_id = decode_token(creds.credentials) if creds else None
    user = await db.get(User, user_id) if user_id else None
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Nicht angemeldet")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def is_staff_role(role: str) -> bool:
    return role in (Role.lecturer, Role.tutor)


async def get_course_role(db: AsyncSession, user: User, course_id: int) -> str | None:
    return await db.scalar(
        select(Enrollment.role).where(Enrollment.user_id == user.id, Enrollment.course_id == course_id)
    )


async def course_access(db: AsyncSession, user: User, course_id: int, *, staff: bool = False) -> Course:
    """Return the course if the user is enrolled (and staff, if required). 404/403 otherwise."""
    course = await db.get(Course, course_id)
    if not course:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kurs nicht gefunden")
    role = await get_course_role(db, user, course_id)
    if role is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nicht in diesem Kurs eingeschrieben")
    if staff and not is_staff_role(role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur für Lehrende und Tutoren")
    return course
