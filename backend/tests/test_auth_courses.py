async def test_login_rejects_bad_password(client):
    res = await client.post("/api/auth/login", json={"username": "prof", "password": "nope"})
    assert res.status_code == 401


async def test_me_requires_auth(client):
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_me(client, prof):
    res = await client.get("/api/auth/me", headers=prof)
    assert res.json()["role"] == "lecturer"


async def test_register_and_join_course(client):
    res = await client.post(
        "/api/auth/register",
        json={"username": "dora", "display_name": "Dora", "password": "secret"},
    )
    assert res.status_code == 201
    headers = {"Authorization": f"Bearer {res.json()['token']}"}
    assert (await client.get("/api/courses", headers=headers)).json() == []

    res = await client.post("/api/courses/join", json={"join_code": "ads2026"}, headers=headers)
    assert res.status_code == 200
    assert res.json()["my_role"] == "student"
    assert len((await client.get("/api/courses", headers=headers)).json()) == 1


async def test_duplicate_register(client):
    body = {"username": "anna", "display_name": "x", "password": "secret"}
    assert (await client.post("/api/auth/register", json=body)).status_code == 409


async def test_student_cannot_create_or_edit_course(client, student, course_id):
    assert (await client.post("/api/courses", json={"code": "X", "title": "X"}, headers=student)).status_code == 403
    res = await client.patch(f"/api/courses/{course_id}", json={"title": "hacked"}, headers=student)
    assert res.status_code == 403


async def test_lecturer_creates_course(client, prof):
    res = await client.post("/api/courses", json={"code": "MA01", "title": "Analysis"}, headers=prof)
    assert res.status_code == 201
    course = res.json()
    assert course["my_role"] == "lecturer" and len(course["join_code"]) == 6


async def test_non_member_gets_403(client, course_id):
    res = await client.post(
        "/api/auth/register", json={"username": "eve", "display_name": "Eve", "password": "secret"}
    )
    headers = {"Authorization": f"Bearer {res.json()['token']}"}
    assert (await client.get(f"/api/courses/{course_id}", headers=headers)).status_code == 403
