from app.services.embedding_service import cosine, embed, keywords, tokenize


def test_embedding_is_normalized_and_deterministic():
    a, b = embed("Dynamic programming"), embed("Dynamic programming")
    assert a == b
    assert abs(sum(x * x for x in a) - 1.0) < 1e-4


def test_similar_questions_are_closer_than_unrelated():
    q1 = embed("When do I use memoization and when bottom-up in dynamic programming?")
    q2 = embed("What is the difference between memoization and bottom-up DP?")
    q3 = embed("Why does Dijkstra not work with negative edges?")
    assert cosine(q1, q2) > cosine(q1, q3) + 0.15


def test_tokenize_handles_umlauts_stopwords_and_inflection():
    assert tokenize("Die Größe der Rekursion") == ["groess", "rekursion"]
    assert tokenize("Rekursionen") == tokenize("Rekursion")
    assert tokenize("Kanten") == tokenize("Kante")
    assert tokenize("What is the running time of the edges") == tokenize("running time edge")


def test_keywords():
    assert keywords(["knapsack knapsack weight", "knapsack capacity"], top=1) == ["knapsack"]
