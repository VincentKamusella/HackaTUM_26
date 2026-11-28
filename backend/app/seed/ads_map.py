"""Concept map for the ADS demo course (hand-written, validated by concept_map.MapSpec) and sample solutions."""

CONCEPT_MAP = {
    "nodes": [
        # topics (what the exam asks)
        {
            "key": "runtime_analysis",
            "title": "Running time analysis",
            "kind": "topic",
            "refs": ["Lecture 3, slide 3-5"],
            "description": "Analyse recursive algorithms with recurrences.",
        },
        {
            "key": "sorting",
            "title": "Sorting",
            "kind": "topic",
            "refs": ["Lecture 3"],
            "description": "Mergesort, Quicksort and the lower bound.",
        },
        {
            "key": "dynamic_programming",
            "title": "Dynamic programming",
            "kind": "topic",
            "refs": ["Lecture 5"],
            "description": "Optimal substructure, overlapping subproblems, tables.",
        },
        {
            "key": "shortest_paths",
            "title": "Shortest paths",
            "kind": "topic",
            "refs": ["Lecture 6"],
            "description": "Dijkstra and Bellman-Ford.",
        },
        # concepts
        {
            "key": "master_theorem",
            "title": "Master theorem",
            "kind": "concept",
            "refs": ["Lecture 3, slide 5"],
            "description": "Solve T(n) = a·T(n/b) + f(n) by comparing f(n) with n^(log_b a).",
        },
        {
            "key": "recurrences",
            "title": "Recurrences",
            "kind": "concept",
            "refs": ["Lecture 3, slide 3"],
            "description": "Read a, b and f(n) off a divide-and-conquer recurrence.",
        },
        {
            "key": "asymptotics",
            "title": "Asymptotic notation",
            "kind": "concept",
            "description": "O, Ω, Θ and comparing growth rates.",
        },
        {
            "key": "logarithms",
            "title": "Logarithms",
            "kind": "concept",
            "description": "Logarithm rules used in running times.",
        },
        {
            "key": "quicksort",
            "title": "Quicksort",
            "kind": "concept",
            "refs": ["Lecture 3, slide 6"],
            "description": "Pivot, partition, recursion.",
        },
        {
            "key": "knapsack",
            "title": "0/1 knapsack",
            "kind": "concept",
            "refs": ["Lecture 5"],
            "description": "OPT(i, w) recurrence and DP table.",
        },
        {
            "key": "complexity_input_size",
            "title": "Input size and complexity",
            "kind": "concept",
            "description": "Running time is measured in the length of the input encoding.",
        },
        {
            "key": "dijkstra",
            "title": "Dijkstra's algorithm",
            "kind": "concept",
            "refs": ["Lecture 6, slide 3"],
            "description": "Greedy shortest paths with a priority queue.",
        },
        {
            "key": "relaxation",
            "title": "Edge relaxation",
            "kind": "concept",
            "refs": ["Lecture 6, slide 2"],
            "description": "if d(u) + w(u, v) < d(v) then d(v) = d(u) + w(u, v).",
        },
        {
            "key": "bellman_ford",
            "title": "Bellman-Ford",
            "kind": "concept",
            "refs": ["Lecture 6, slide 5"],
            "description": "Relax all edges |V| − 1 times; detects negative cycles.",
        },
        # atoms
        {
            "key": "eval_log_b_a",
            "title": "Evaluating log_b(a)",
            "kind": "atom",
            "refs": ["Lecture 3, slide 5"],
            "description": "log_b(a) is the exponent x with b^x = a, e.g. log_2(4) = 2.",
            "misconceptions": [
                {
                    "id": "log_inverted",
                    "type": "gap",
                    "label": "Computes log_b(a) as a/b or b/a instead of the exponent x with b^x = a.",
                    "signals": [r"log_?2\s*\(?4\)?\s*=\s*(1/2|0[.,]5|4\s*/\s*2)", r"log_?b\s*\(?a\)?\s*=\s*a\s*/\s*b"],
                },
            ],
            "check": {"question": "What is log_3(9), and why?", "answer": "2, because 3² = 9.", "accept": [r"\b2\b"]},
        },
        {
            "key": "compare_f_with_critical",
            "title": "Comparing f(n) with n^(log_b a)",
            "kind": "atom",
            "refs": ["Lecture 3, slide 5"],
            "description": "Decide whether f(n) grows polynomially slower, equally fast or polynomially faster.",
            "misconceptions": [
                {
                    "id": "case_by_feeling",
                    "type": "misconception",
                    "label": "Picks the case without comparing f(n) to n^(log_b a).",
                    "signals": [r"case\s*3.*(because|since)\s*f\(n\)\s*=\s*n\b"],
                },
            ],
            "check": {
                "question": "For T(n) = 8T(n/2) + n², is f(n) smaller, equal or larger than n^(log_b a)?",
                "answer": "Smaller: n^(log_2 8) = n³ and n² = O(n^(3−ε)), so case 1.",
                "accept": [r"small|less|case\s*1|n\^?3|n³"],
            },
        },
        {
            "key": "read_recurrence",
            "title": "Reading a, b, f(n)",
            "kind": "atom",
            "description": "a = number of subproblems, b = factor by which n shrinks, f(n) = divide + combine cost.",
            "misconceptions": [
                {
                    "id": "a_b_swapped",
                    "type": "misconception",
                    "label": "Swaps a and b (number of subproblems vs shrink factor).",
                    "signals": [r"a\s*=\s*2\s*,\s*b\s*=\s*4"],
                },
            ],
            "check": {
                "question": "In T(n) = 3T(n/4) + n, what are a and b?",
                "answer": "a = 3, b = 4.",
                "accept": [r"a\s*=\s*3.*b\s*=\s*4"],
            },
        },
        {
            "key": "poly_vs_log_factor",
            "title": "Polynomial vs logarithmic factor",
            "kind": "atom",
            "description": "n log n is larger than n, but not by a polynomial factor n^ε.",
            "check": {
                "question": "Is n log n = Ω(n^(1+ε)) for some ε > 0?",
                "answer": "No, log n grows slower than any n^ε.",
                "accept": [r"\bno\b|nicht|not"],
            },
        },
        {
            "key": "pivot_partition",
            "title": "Partition around the pivot",
            "kind": "atom",
            "refs": ["Lecture 3, slide 6"],
            "description": "Elements ≤ pivot go left, > pivot go right; the pivot ends in its final position.",
            "check": {
                "question": "Partition [4, 7, 1, 3] with pivot 4.",
                "answer": "[1, 3] 4 [7]",
                "accept": [r"\[?\s*1\s*,\s*3\s*\]?\s*,?\s*4\s*,?\s*\[?\s*7"],
            },
        },
        {
            "key": "pseudo_polynomial",
            "title": "Pseudo-polynomial running time",
            "kind": "atom",
            "refs": ["Lecture 5, slide 9"],
            "description": "Θ(n·W) is polynomial in the value W but exponential in its bit length log W.",
            "misconceptions": [
                {
                    "id": "nw_is_polynomial",
                    "type": "misconception",
                    "label": "Thinks Θ(n·W) is polynomial in the input size, so knapsack would be in P.",
                    "signals": [r"(polynomial|in\s+P)\b(?!.*bit)", r"knapsack\s+is\s+in\s+P"],
                },
            ],
            "check": {
                "question": "W needs how many bits in the input, and what does that make Θ(n·W)?",
                "answer": "About log W bits, so W = 2^(bits): Θ(n·W) is exponential in the input length.",
                "accept": [r"log\s*W|bits?.*exponent|exponent"],
            },
        },
        {
            "key": "greedy_choice_final",
            "title": "Greedy choice: final vertices never improve",
            "kind": "atom",
            "refs": ["Lecture 6, slide 4"],
            "description": "Dijkstra fixes the closest unvisited vertex; this is only safe without negative edges.",
            "misconceptions": [
                {
                    "id": "update_final",
                    "type": "misconception",
                    "label": "Updates the distance of a vertex that is already final.",
                    "signals": [r"(update|correct|improve)s?\s+(the\s+)?(final|visited)"],
                },
            ],
            "check": {
                "question": "Why may Dijkstra never change the distance of a final vertex (with w ≥ 0)?",
                "answer": "Every other path goes through a vertex with distance ≥ the final one and edges are ≥ 0, so it cannot be shorter.",
                "accept": [r"non-?negative|≥\s*0|>=\s*0|cannot be shorter|no shorter"],
            },
        },
        {
            "key": "min_extraction",
            "title": "Pick the smallest tentative distance",
            "kind": "atom",
            "refs": ["Lecture 6, slide 3"],
            "description": "Next final vertex = unvisited vertex with the smallest d(v), not the next neighbour.",
            "misconceptions": [
                {
                    "id": "bfs_order",
                    "type": "gap",
                    "label": "Finalises vertices in neighbour (BFS) order instead of by smallest d(v).",
                    "signals": [r"order\s*:?\s*s\s*,\s*a\s*,\s*b", r"s\s*,\s*a\s*\(4\)"],
                },
            ],
            "check": {
                "question": "d = {a: 4, b: 1, c: ∞}, none final except s. Which vertex becomes final next?",
                "answer": "b, because it has the smallest tentative distance 1.",
                "accept": [r"\bb\b"],
            },
        },
    ],
    "edges": [
        ["runtime_analysis", "master_theorem"],
        ["runtime_analysis", "recurrences"],
        ["master_theorem", "recurrences"],
        ["master_theorem", "asymptotics"],
        ["master_theorem", "logarithms"],
        ["recurrences", "read_recurrence"],
        ["asymptotics", "compare_f_with_critical"],
        ["asymptotics", "poly_vs_log_factor"],
        ["logarithms", "eval_log_b_a"],
        ["sorting", "quicksort"],
        ["quicksort", "pivot_partition"],
        ["sorting", "asymptotics"],
        ["dynamic_programming", "knapsack"],
        ["knapsack", "complexity_input_size"],
        ["complexity_input_size", "pseudo_polynomial"],
        ["complexity_input_size", "logarithms"],
        ["shortest_paths", "dijkstra"],
        ["shortest_paths", "bellman_ford"],
        ["dijkstra", "relaxation"],
        ["dijkstra", "min_extraction"],
        ["dijkstra", "greedy_choice_final"],
        ["bellman_ford", "relaxation"],
    ],
    "links": [
        {"task": 1, "part": "a", "nodes": ["master_theorem"], "slips": [r"n\^?\(?2\)?\s*\*\s*log|Θ\(n\^?3\)"]},
        {"task": 1, "part": "b", "nodes": ["master_theorem", "asymptotics"]},
        {"task": 2, "part": "a", "nodes": ["quicksort"]},
        {"task": 2, "part": "b", "nodes": ["quicksort", "asymptotics"]},
        {"task": 3, "part": "a", "nodes": ["knapsack"]},
        {"task": 3, "part": "b", "nodes": ["knapsack"]},
        {"task": 3, "part": "c", "nodes": ["knapsack"]},
        {"task": 3, "part": "d", "nodes": ["knapsack", "complexity_input_size"]},
        {"task": 4, "part": "a", "nodes": ["dijkstra"], "slips": [r"c\s*\(\s*6\s*\)|c\s*=\s*6"]},
        {"task": 4, "part": "b", "nodes": ["dijkstra"]},
        {"task": 4, "part": "c", "nodes": ["bellman_ford"]},
    ],
}

# Sample uploads for the demo: one task, three learner paths (typed steps; a photo works the same with Claude).
SAMPLES = {
    1: [
        {
            "label": "A · correct",
            "path": "correct",
            "part": "a",
            "text": (
                "1. a = 4, b = 2, f(n) = n\n"
                "2. n^(log_2 4) = n^2\n"
                "3. f(n) = n = O(n^(2-ε)) with ε = 1, so case 1\n"
                "4. T(n) = Θ(n^2)"
            ),
        },
        {
            "label": "B · knowledge gap",
            "path": "gap",
            "part": "a",
            "text": (
                "1. a = 4, b = 2, f(n) = n\n"
                "2. log_2(4) = 4/2 = 2, so n^(log_b a) = n^2\n"
                "3. f(n) = n is smaller, case 1\n"
                "4. T(n) = Θ(n^2)"
            ),
        },
        {
            "label": "C · calculation slip",
            "path": "slip",
            "part": "a",
            "text": (
                "1. a = 4, b = 2, f(n) = n\n"
                "2. log_2(4) = 2, so n^(log_b a) = n^2\n"
                "3. f(n) = n is polynomially smaller, case 1\n"
                "4. T(n) = Θ(n^3)"
            ),
        },
    ],
    4: [
        {
            "label": "A · correct",
            "path": "correct",
            "part": "a",
            "text": (
                "1. d(s) = 0, s final. Relax: d(a) = 4, d(b) = 1\n"
                "2. smallest is b (1), b final. Relax: d(a) = min(4, 1+2) = 3, d(c) = 6\n"
                "3. smallest is a (3), a final. Relax: d(c) = min(6, 3+1) = 4\n"
                "4. c final with 4. Order: s, b, a, c"
            ),
        },
        {
            "label": "B · knowledge gap",
            "path": "gap",
            "part": "a",
            "text": (
                "1. d(s) = 0, s final. Neighbours a and b\n"
                "2. take a next: s, a (4), then b (1)\n"
                "3. d(c) = 5 via a\n"
                "4. Order: s, a, b, c"
            ),
        },
        {
            "label": "C · calculation slip",
            "path": "slip",
            "part": "a",
            "text": (
                "1. d(s) = 0, s final. Relax: d(a) = 4, d(b) = 1\n"
                "2. b final. Relax: d(a) = 3, d(c) = 6\n"
                "3. a final. Relax: c = 6 stays\n"
                "4. Order: s, b, a, c"
            ),
        },
    ],
}
