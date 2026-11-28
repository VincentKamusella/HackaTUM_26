import pymupdf

from app.seed import content, generate
from app.services.document_processor import Page, strip_repeated_lines


def test_strip_repeated_lines_removes_footer():
    topics = ["Mergesort", "Quicksort", "Heapsort", "Radixsort", "Bucketsort"]
    pages = [
        Page(i, topic, f"{topic}\nWie funktioniert {topic}?\nLaufzeit von {topic}\nADS · Folie {i}/5")
        for i, topic in enumerate(topics, start=1)
    ]
    cleaned = strip_repeated_lines(pages)
    assert all("Folie" not in p.text for p in cleaned)
    assert cleaned[0].text == "Mergesort\nWie funktioniert Mergesort?\nLaufzeit von Mergesort"
    assert cleaned[0].heading == "Mergesort"


async def test_seeded_documents_are_ready(client, student, course_id):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=student)).json()
    assert {d["kind"] for d in docs} >= {"slides", "exam", "exercise"}
    assert all(d["status"] == "ready" for d in docs)
    homework = [d for d in docs if d["kind"] == "exercise"]
    assert homework and homework[0]["is_homework"]


async def test_document_detail_keeps_page_references(client, student, course_id):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=student)).json()
    dp = next(d for d in docs if "Dynamische" in d["title"] and d["kind"] == "slides")
    detail = (await client.get(f"/api/documents/{dp['id']}", headers=student)).json()
    assert detail["renderable"] is True
    pages = {p["page"]: p for p in detail["pages"]}
    assert pages[8]["heading"] == "0/1-Rucksackproblem"
    assert "OPT(i, w)" in pages[8]["text"]
    assert "Folie 8/12" not in pages[8]["text"]  # running footer stripped


async def test_upload_pdf_and_render_page(client, prof, course_id):
    data = generate.slides_pdf(content.LECTURE_GRAPHS)
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=prof,
        files={"file": ("graphen.pdf", data, "application/pdf")},
        data={"title": "Graphen (PDF)", "kind": "slides", "lecture_number": "6"},
    )
    assert res.status_code == 201, res.text
    doc = res.json()
    assert doc["status"] == "ready" and doc["page_count"] == len(content.LECTURE_GRAPHS["slides"])

    token = prof["Authorization"].split()[1]
    img = await client.get(f"/api/documents/{doc['id']}/pages/2.png", params={"token": token})
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert (await client.get(f"/api/documents/{doc['id']}/pages/99.png", params={"token": token})).status_code == 404
    assert (await client.get(f"/api/documents/{doc['id']}/pages/1.png")).status_code == 401

    assert (await client.delete(f"/api/documents/{doc['id']}", headers=prof)).status_code == 204


async def test_upload_markdown_pages(client, prof, course_id):
    text = "# Hashing\nHashfunktionen verteilen Schlüssel.\n---\n# Kollisionen\nVerkettung oder offene Adressierung."
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=prof,
        files={"file": ("hashing.md", text.encode(), "text/markdown")},
        data={"kind": "script"},
    )
    doc = res.json()
    detail = (await client.get(f"/api/documents/{doc['id']}", headers=prof)).json()
    assert [p["heading"] for p in detail["pages"]] == ["Hashing", "Kollisionen"]
    await client.delete(f"/api/documents/{doc['id']}", headers=prof)


async def test_corrupt_pdf_marked_failed(client, prof, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=prof,
        files={"file": ("kaputt.pdf", b"not a pdf", "application/pdf")},
        data={"kind": "other"},
    )
    assert res.status_code == 201 and res.json()["status"] == "failed"
    await client.delete(f"/api/documents/{res.json()['id']}", headers=prof)


async def test_student_cannot_upload_and_bad_format_rejected(client, student, prof, course_id):
    pdf = pymupdf.open()
    pdf.new_page()
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=student,
        files={"file": ("x.pdf", pdf.tobytes(), "application/pdf")},
    )
    assert res.status_code == 403
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=prof,
        files={"file": ("x.exe", b"MZ", "application/octet-stream")},
    )
    assert res.status_code == 400


async def test_style_profile_learned(client, prof, course_id):
    course = (await client.get(f"/api/courses/{course_id}", headers=prof)).json()
    style = course["style_profile"]
    assert style["language"] == "de"
    assert "O-Notation" in style["notation"]
    assert style["template_document_id"] is not None  # the PPTX lecture acts as slide template
    assert "Folie" not in style["key_terms"]
