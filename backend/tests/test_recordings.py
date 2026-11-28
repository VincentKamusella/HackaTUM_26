from app.services.document_processor import extract_transcript


def test_transcript_segments_by_time_window():
    text = "[00:00] Hello\n[01:00] one\nmore\n[02:30] two\n[03:10] three\n[05:00] four"
    pages = extract_transcript(text, window=120)
    assert [p.heading for p in pages] == ["from 0:00", "from 2:30", "from 5:00"]
    assert "[1:00] one more" in pages[0].text


def test_plain_text_is_not_a_transcript():
    assert extract_transcript("Chapter 1\nText without timestamps") is None


async def test_search_finds_moment_in_recording(client, student, course_id):
    hits = (
        await client.get(
            f"/api/courses/{course_id}/search", params={"q": "memoization cache top-down recursion"}, headers=student
        )
    ).json()
    recording = [h for h in hits if h["kind"] == "recording"]
    assert recording and recording[0]["label"].startswith("Recording L5, from ")
