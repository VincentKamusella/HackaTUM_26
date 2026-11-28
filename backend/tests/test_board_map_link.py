"""Problem board -> knowledge map: each problem cluster links to the node it is about."""

from types import SimpleNamespace as NS

from app.services.concept_map import match_concept

NODES = [
    NS(id=1, kind="topic", title="Running time analysis", refs=["Lecture 3, slide 3-5"]),
    NS(id=2, kind="topic", title="Sorting", refs=["Lecture 3"]),
    NS(id=5, kind="concept", title="Master theorem", refs=["Lecture 3, slide 5"]),
    NS(id=12, kind="concept", title="Dijkstra's algorithm", refs=["Lecture 6, slide 3"]),
    NS(id=21, kind="atom", title="Greedy choice: final vertices never improve", refs=["Lecture 6, slide 4"]),
]


def cluster(title, page=None, goal=""):
    return NS(title=title, learning_objective=goal, page=page)


def test_title_words_win():
    assert match_concept(NODES, cluster("master · theorem · apply"), None) == 5
    assert match_concept(NODES, cluster("Why no negative edges with Dijkstra?", 4), NS(lecture_number=6)) == 12


def test_compound_words_match():
    assert match_concept(NODES, cluster("Mergesort", 4), NS(lecture_number=3)) == 2


def test_slide_alone_is_enough():
    assert match_concept(NODES, cluster("Stuck here", 4), NS(lecture_number=6)) == 21


def test_no_match_no_link():
    assert match_concept(NODES, cluster("Hash tables"), None) is None
