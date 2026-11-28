from app.services.document_processor import extract_transcript


def test_transcript_segments_by_time_window():
    text = "[00:00] Hallo\n[01:00] eins\nweiter\n[02:30] zwei\n[03:10] drei\n[05:00] vier"
    pages = extract_transcript(text, window=120)
    assert [p.heading for p in pages] == ["ab 0:00", "ab 2:30", "ab 5:00"]
    assert "[1:00] eins weiter" in pages[0].text


def test_plain_text_is_not_a_transcript():
    assert extract_transcript("Kapitel 1\nText ohne Zeitmarken") is None


async def test_search_finds_moment_in_recording(client, student, course_id):
    hits = (
        await client.get(
            f"/api/courses/{course_id}/search", params={"q": "Memoization Cache top-down Rekursion"}, headers=student
        )
    ).json()
    recording = [h for h in hits if h["kind"] == "recording"]
    assert recording and recording[0]["label"].startswith("Aufzeichnung VL 5, ab ")
