import base64
import hashlib
import hmac
import time
import uuid
from urllib.parse import quote

import pytest

from app.core.config import get_settings

URL = "http://test/api/lti/launch"


def sign(params: dict, secret: str) -> str:
    """Independent RFC 5849 HMAC-SHA1 signer (as an LMS would do it)."""

    def enc(s):
        return quote(str(s), safe="~-._")

    norm = "&".join(f"{k}={v}" for k, v in sorted((enc(k), enc(v)) for k, v in params.items()))
    base = f"POST&{enc(URL)}&{enc(norm)}"
    return base64.b64encode(hmac.new(f"{enc(secret)}&".encode(), base.encode(), hashlib.sha1).digest()).decode()


def launch_params(roles="Learner", user_id="u-42", **extra) -> dict:
    params = {
        "lti_message_type": "basic-lti-launch-request",
        "lti_version": "LTI-1p0",
        "resource_link_id": "r1",
        "user_id": user_id,
        "roles": roles,
        "lis_person_name_full": "Moodle Student",
        "context_id": "moodle-course-7",
        "context_title": "Algorithmen (Moodle)",
        "context_label": "ADS-M",
        "tool_consumer_instance_guid": "moodle.example.org",
        "oauth_consumer_key": "lernloop",
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_nonce": uuid.uuid4().hex,
        "oauth_version": "1.0",
        **extra,
    }
    params["oauth_signature"] = sign(params, "s3cret")
    return params


@pytest.fixture
def lti_secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "lti_shared_secret", "s3cret")


async def test_lti_not_configured(client):
    assert (await client.post("/api/lti/launch", data=launch_params())).status_code == 501


async def test_lti_launch_creates_user_course_and_signs_in(client, lti_secret):
    res = await client.post("/api/lti/launch", data=launch_params())
    assert res.status_code == 303
    fragment = res.headers["location"].split("#", 1)[1]
    values = dict(p.split("=", 1) for p in fragment.split("&"))
    headers = {"Authorization": f"Bearer {values['token']}"}
    me = (await client.get("/api/auth/me", headers=headers)).json()
    assert me["display_name"] == "Moodle Student" and me["role"] == "student"
    course = (await client.get(f"/api/courses/{values['course']}", headers=headers)).json()
    assert course["title"] == "Algorithmen (Moodle)" and course["my_role"] == "student"
    assert values["next"] == "/pages/student.html"

    # instructor of the same LMS course lands in the same LernLoop course as lecturer
    res = await client.post("/api/lti/launch", data=launch_params(roles="Instructor", user_id="t-1"))
    values2 = dict(p.split("=", 1) for p in res.headers["location"].split("#", 1)[1].split("&"))
    assert values2["course"] == values["course"] and values2["next"] == "/pages/lecturer.html"


async def test_lti_rejects_bad_signature_and_replay(client, lti_secret):
    params = launch_params()
    tampered = {**params, "roles": "Instructor"}
    assert (await client.post("/api/lti/launch", data=tampered)).status_code == 401
    assert (await client.post("/api/lti/launch", data=params)).status_code == 303
    assert (await client.post("/api/lti/launch", data=params)).status_code == 401  # nonce replay
    old = launch_params(oauth_timestamp=str(int(time.time()) - 3600))
    assert (await client.post("/api/lti/launch", data=old)).status_code == 401
