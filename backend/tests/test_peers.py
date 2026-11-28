import io

import pymupdf

from app.services import llm, peer_service
from app.services.peer_service import PhotoAnalysis


def png_bytes() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4, 4), False)
    return pix.tobytes("png")


async def new_exercise(client, headers, course_id):
    res = await client.post(f"/api/courses/{course_id}/exercises", headers=headers, json={"topic": "Quicksort"})
    return res.json()["id"]


async def test_photo_requires_claude_and_validates(client, student, course_id):
    ex = await new_exercise(client, student, course_id)
    res = await client.post(
        f"/api/exercises/{ex}/photo", headers=student, files={"file": ("a.txt", b"x", "text/plain")}
    )
    assert res.status_code == 400
    res = await client.post(
        f"/api/exercises/{ex}/photo", headers=student, files={"file": ("s.png", png_bytes(), "image/png")}
    )
    assert res.status_code == 503


async def test_photo_analysis_with_claude(client, student, course_id, monkeypatch):
    ex = await new_exercise(client, student, course_id)
    seen = {}

    async def fake_structured(system, prompt, schema, **kwargs):
        seen["image"] = kwargs["images"][0]["source"]["media_type"]
        seen["system"] = system
        return PhotoAnalysis(
            transcription="1. ...", all_correct=False, first_error_step=2, error_description="Pivot falsch", hint="h"
        )

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(peer_service.llm, "structured", fake_structured)
    res = await client.post(
        f"/api/exercises/{ex}/photo", headers=student, files={"file": ("s.png", io.BytesIO(png_bytes()), "image/png")}
    )
    assert res.status_code == 200 and res.json()["first_error_step"] == 2
    assert seen["image"] == "image/png" and "without revealing the correct result" in seen["system"]


async def test_study_group_opt_in_and_matching(client, student, student2, course_id):
    assert (await client.get(f"/api/courses/{course_id}/study-groups", headers=student)).json() == {
        "opted_in": False,
        "matches": [],
    }
    # student2 struggles with Bellman-Ford (solution revealed), student solves it alone
    for headers, solve in ((student2, False), (student, True)):
        ex = (
            await client.post(f"/api/courses/{course_id}/exercises", headers=headers, json={"topic": "Bellman-Ford"})
        ).json()
        if solve:
            await client.post(f"/api/exercises/{ex['id']}/check", headers=headers, json={"answer": "x"})
            await client.post(f"/api/exercises/{ex['id']}/check", headers=headers, json={"answer": ex["statement"]})
        for _ in range(3):
            await client.post(f"/api/exercises/{ex['id']}/hint", headers=headers)
        await client.post(f"/api/exercises/{ex['id']}/solution", headers=headers)

    await client.post(f"/api/courses/{course_id}/study-groups/opt-in", headers=student, json={"note": "Mo abends"})
    alone = (await client.get(f"/api/courses/{course_id}/study-groups", headers=student)).json()
    assert alone["opted_in"] is True and alone["matches"] == []  # nobody else consented yet

    await client.post(f"/api/courses/{course_id}/study-groups/opt-in", headers=student2, json={})
    data = (await client.get(f"/api/courses/{course_id}/study-groups", headers=student2)).json()
    assert data["matches"][0]["name"] == "Anna" and data["matches"][0]["note"] == "Mo abends"

    assert (await client.delete(f"/api/courses/{course_id}/study-groups/opt-in", headers=student)).status_code == 204
    data = (await client.get(f"/api/courses/{course_id}/study-groups", headers=student2)).json()
    assert data["matches"] == []
