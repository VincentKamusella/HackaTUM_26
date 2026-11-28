from app.services.embedding_service import cosine, embed, keywords, tokenize


def test_embedding_is_normalized_and_deterministic():
    a, b = embed("Dynamische Programmierung"), embed("Dynamische Programmierung")
    assert a == b
    assert abs(sum(x * x for x in a) - 1.0) < 1e-4


def test_similar_questions_are_closer_than_unrelated():
    q1 = embed("Wann nehme ich Memoization und wann Bottom-up bei dynamischer Programmierung?")
    q2 = embed("Was ist der Unterschied zwischen Memoization und bottom-up DP?")
    q3 = embed("Warum funktioniert Dijkstra nicht mit negativen Kanten?")
    assert cosine(q1, q2) > cosine(q1, q3) + 0.15


def test_tokenize_handles_umlauts_stopwords_and_inflection():
    assert tokenize("Die Größe der Rekursion") == ["groess", "rekursion"]
    assert tokenize("Rekursionen") == tokenize("Rekursion")
    assert tokenize("Kanten") == tokenize("Kante")


def test_keywords():
    assert keywords(["Rucksack Rucksack Gewicht", "Rucksack Kapazität"], top=1) == ["Rucksack"]
