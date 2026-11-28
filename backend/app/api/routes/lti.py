"""LMS integration (Moodle, ILIAS) via LTI 1.1 basic launch.

Configure in the LMS as "External tool": launch URL `<host>/api/lti/launch`, consumer key and
shared secret from LTI_CONSUMER_KEY / LTI_SHARED_SECRET. The launch request is verified with
the OAuth 1.0a HMAC-SHA1 signature, the user and course are mapped, and the browser is signed in.
LTI 1.3 (OIDC + JWT) would be the next step for production deployments.
"""

import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.api.deps import DB
from app.core.config import get_settings
from app.core.security import create_token, hash_password
from app.models import Course, Enrollment, Role, User

router = APIRouter(prefix="/lti", tags=["lti"])

MAX_CLOCK_SKEW = 300
_seen_nonces: dict[str, float] = {}


def _enc(value: str) -> str:
    return quote(value, safe="~-._")


def oauth_signature(method: str, url: str, params: dict[str, str], secret: str) -> str:
    """OAuth 1.0a HMAC-SHA1 signature (RFC 5849 §3.4) over all params except oauth_signature."""
    pairs = sorted((_enc(k), _enc(v)) for k, v in params.items() if k != "oauth_signature")
    normalized = "&".join(f"{k}={v}" for k, v in pairs)
    base = "&".join([method.upper(), _enc(url), _enc(normalized)])
    key = f"{_enc(secret)}&"
    return base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()


def _launch_url(request: Request) -> str:
    settings = get_settings()
    if settings.lti_launch_url:
        return settings.lti_launch_url
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("host", request.url.netloc)
    return f"{proto}://{host}{request.url.path}"


def _check_nonce(nonce: str, timestamp: int) -> None:
    now = time.time()
    for n, t in list(_seen_nonces.items()):
        if now - t > MAX_CLOCK_SKEW:
            del _seen_nonces[n]
    if abs(now - timestamp) > MAX_CLOCK_SKEW:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "LTI: Zeitstempel ungültig")
    if nonce in _seen_nonces:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "LTI: Nonce bereits verwendet")
    _seen_nonces[nonce] = now


def _role(lti_roles: str) -> str:
    roles = lti_roles.lower()
    if "instructor" in roles or "administrator" in roles:
        return Role.lecturer
    if "teachingassistant" in roles or "mentor" in roles:
        return Role.tutor
    return Role.student


@router.post("/launch")
async def launch(request: Request, db: DB):
    settings = get_settings()
    if not settings.lti_shared_secret:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "LTI ist nicht konfiguriert (LTI_SHARED_SECRET)")
    params = {k: str(v) for k, v in (await request.form()).items()}
    if params.get("oauth_consumer_key") != settings.lti_consumer_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "LTI: unbekannter Consumer Key")
    if params.get("oauth_signature_method") != "HMAC-SHA1":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "LTI: nur HMAC-SHA1 unterstützt")
    expected = oauth_signature("POST", _launch_url(request), params, settings.lti_shared_secret)
    if not hmac.compare_digest(expected, params.get("oauth_signature", "")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "LTI: Signatur ungültig")
    _check_nonce(params.get("oauth_nonce", ""), int(params.get("oauth_timestamp", "0") or 0))
    if params.get("lti_message_type") != "basic-lti-launch-request" or not params.get("user_id"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "LTI: ungültige Launch-Anfrage")

    consumer = params.get("tool_consumer_instance_guid", settings.lti_consumer_key)
    username = f"lti_{hashlib.sha256(f'{consumer}:{params["user_id"]}'.encode()).hexdigest()[:16]}"
    role = _role(params.get("roles", ""))
    user = await db.scalar(select(User).where(User.username == username))
    if user is None:
        name = params.get("lis_person_name_full") or params.get("lis_person_name_given") or "Studierende:r"
        user = User(
            username=username, display_name=name[:128], password_hash=hash_password(secrets.token_hex(16)), role=role
        )
        db.add(user)
        await db.flush()

    context = params.get("context_id", "default")
    join_code = f"LTI{hashlib.sha256(f'{consumer}:{context}'.encode()).hexdigest()[:9].upper()}"
    course = await db.scalar(select(Course).where(Course.join_code == join_code))
    if course is None:
        course = Course(
            code=(params.get("context_label") or "LMS")[:32],
            title=(params.get("context_title") or "LMS-Kurs")[:256],
            join_code=join_code,
            owner_id=user.id,
        )
        db.add(course)
        await db.flush()
    enrollment = await db.scalar(
        select(Enrollment).where(Enrollment.user_id == user.id, Enrollment.course_id == course.id)
    )
    if enrollment is None:
        db.add(Enrollment(user_id=user.id, course_id=course.id, role=role))
    await db.commit()

    page = "student.html" if role == Role.student else "lecturer.html"
    return RedirectResponse(
        f"/index.html#token={create_token(user.id)}&course={course.id}&next=/pages/{page}",
        status_code=status.HTTP_303_SEE_OTHER,
    )
