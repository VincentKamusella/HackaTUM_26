import io

from pptx import Presentation

from app.services import agent_service, llm
from app.services.agent_service import SlideDraft, first_step_hint


async def knapsack_cluster(client, student, prof, course_id) -> int:
    for text in ("Why is the knapsack algorithm pseudo-polynomial?", "What does pseudo-polynomial running time mean?"):
        q = (
            await client.post(
                f"/api/courses/{course_id}/questions", headers=student, json={"text": text, "with_answer": False}
            )
        ).json()
    return q["cluster_id"]


async def generate(client, headers, cluster_id, kind):
    return await client.post(f"/api/clusters/{cluster_id}/materials", headers=headers, json={"kind": kind})


def test_first_step_hint_does_not_reveal_solution():
    hint = first_step_hint("OPT(i, w) = max(OPT(i−1, w), vᵢ + OPT(i−1, w − wᵢ)). Then fill the table.")
    assert "OPT(i, w) = …" in hint and "max" not in hint


async def test_generate_slide_exercise_faq_offline(client, student, prof, course_id):
    cluster_id = await knapsack_cluster(client, student, prof, course_id)
    slide = (await generate(client, prof, cluster_id, "slide")).json()
    assert slide["status"] == "draft" and slide["minutes_saved"] == 30
    assert slide["content"]["bullets"] and slide["content"]["engine"] == "offline"
    assert any(s["label"] == "Slide 9, Lecture 5" for s in slide["sources"])

    exercise = (await generate(client, prof, cluster_id, "exercise")).json()
    assert len(exercise["content"]["hints"]) == 3
    assert exercise["content"]["solution"]
    assert exercise["sources"][0]["kind"] == "exam"  # built on the old exam task

    faq = (await generate(client, prof, cluster_id, "faq")).json()
    assert "[S1]" in faq["content"]["answer"]


async def test_drafts_hidden_from_students(client, student, prof, course_id):
    cluster_id = await knapsack_cluster(client, student, prof, course_id)
    assert (await generate(client, student, cluster_id, "slide")).status_code == 403
    draft = (await generate(client, prof, cluster_id, "slide")).json()
    assert (await client.get(f"/api/materials/{draft['id']}", headers=student)).status_code == 404
    listed = (await client.get(f"/api/courses/{course_id}/materials", headers=student)).json()
    assert all(m["status"] == "published" for m in listed)


async def test_edit_and_export_pptx_uses_template(client, student, prof, course_id):
    cluster_id = await knapsack_cluster(client, student, prof, course_id)
    draft = (await generate(client, prof, cluster_id, "slide")).json()
    res = await client.patch(
        f"/api/materials/{draft['id']}",
        headers=prof,
        json={"content": {"title": "Pseudo-polynomial – what does it mean?"}},
    )
    assert res.json()["content"]["title"] == "Pseudo-polynomial – what does it mean?"
    assert res.json()["content"]["bullets"] == draft["content"]["bullets"]  # merge, not replace

    token = prof["Authorization"].split()[1]
    res = await client.get(f"/api/materials/{draft['id']}/export.pptx", params={"token": token})
    assert res.status_code == 200
    prs = Presentation(io.BytesIO(res.content))
    assert len(prs.slides) == 1
    assert prs.slides[0].shapes.title.text == "Pseudo-polynomial – what does it mean?"
    assert prs.slide_width == 12192000 or prs.slide_width > 12_000_000  # 16:9 template from the PPTX lecture


async def test_claude_slide_uses_style_and_sources(client, student, prof, course_id, monkeypatch):
    cluster_id = await knapsack_cluster(client, student, prof, course_id)
    seen = {}

    async def fake_structured(system, prompt, schema, **kwargs):
        seen.update(system=system, prompt=prompt)
        return SlideDraft(
            title="Pseudo-polynomial",
            bullets=["Θ(n·W) depends on the numeric value W [S1]"],
            example="W = 2^k",
            speaker_notes="n",
            source_refs=["S1"],
        )

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(agent_service.llm, "structured", fake_structured)
    draft = (await generate(client, prof, cluster_id, "slide")).json()
    assert "Notation: O notation" in seen["system"] and '"we"' in seen["system"]
    assert "[S1] (Slide 9, Lecture 5" in seen["prompt"]  # mapped slide is the first source
    assert draft["content"]["engine"] == "claude" and draft["sources"][0]["label"] == "Slide 9, Lecture 5"
