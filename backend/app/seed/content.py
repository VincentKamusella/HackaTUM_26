"""Self-written demo course material (no third-party copyright): ADS lectures, an old exam, an exercise sheet."""

LECTURE_SORTING = {
    "title": "Lecture 3: Sorting",
    "lecture": 3,
    "slides": [
        (
            "Lecture 3: Sorting",
            [
                "Algorithms and Data Structures – Winter 2026/27",
                "Today: Mergesort, Quicksort, lower bound",
            ],
        ),
        (
            "Learning goals",
            [
                "We can execute and analyse Mergesort and Quicksort",
                "We understand the divide-and-conquer principle",
                "We know the lower bound Ω(n log n) for comparison-based sorting",
            ],
        ),
        (
            "Divide and conquer",
            [
                "Divide the problem into smaller subproblems",
                "Solve the subproblems recursively",
                "Combine the partial solutions into the overall solution",
                "Running time typically as a recurrence: T(n) = a·T(n/b) + f(n)",
            ],
        ),
        (
            "Mergesort",
            [
                "Split the array into two halves",
                "Sort both halves recursively",
                "Merge: combine two sorted sequences in O(n)",
                "Recurrence: T(n) = 2·T(n/2) + Θ(n)  ⇒  T(n) = Θ(n log n)",
                "Stable, but needs Θ(n) additional memory",
            ],
        ),
        (
            "Master theorem",
            [
                "For T(n) = a·T(n/b) + f(n) with a ≥ 1, b > 1 compare f(n) with n^(log_b a)",
                "Case 1: f(n) = O(n^(log_b a − ε))  ⇒  T(n) = Θ(n^(log_b a))",
                "Case 2: f(n) = Θ(n^(log_b a))  ⇒  T(n) = Θ(n^(log_b a) · log n)",
                "Case 3: f(n) = Ω(n^(log_b a + ε)) and regularity  ⇒  T(n) = Θ(f(n))",
                "Example Mergesort: a = 2, b = 2, f(n) = Θ(n)  ⇒  case 2",
            ],
        ),
        (
            "Quicksort",
            [
                "Choose a pivot element p",
                "Partition: all elements ≤ p to the left, all elements > p to the right",
                "Sort both parts recursively, no merge step needed",
                "Best/average case: Θ(n log n), worst case: Θ(n²) with a bad pivot",
                "Randomised pivot: expected running time Θ(n log n)",
            ],
        ),
        (
            "Lower bound for comparison-based sorting",
            [
                "Every comparison-based algorithm corresponds to a decision tree",
                "The tree needs at least n! leaves (all permutations)",
                "Height ≥ log₂(n!) = Ω(n log n)",
                "Therefore: Mergesort is asymptotically optimal",
            ],
        ),
    ],
}

LECTURE_DP = {
    "title": "Lecture 5: Dynamic Programming",
    "lecture": 5,
    "slides": [
        (
            "Lecture 5: Dynamic Programming",
            [
                "Algorithms and Data Structures – Winter 2026/27",
                "Today: memoization, bottom-up, knapsack problem, LCS",
            ],
        ),
        (
            "Learning goals",
            [
                "We recognise when dynamic programming (DP) pays off",
                "We set up a recurrence for the subproblem",
                "We implement DP top-down (memoization) and bottom-up (table)",
                "We analyse running time and memory of DP algorithms",
            ],
        ),
        (
            "Motivation: Fibonacci",
            [
                "fib(n) = fib(n−1) + fib(n−2), fib(0) = 0, fib(1) = 1",
                "Naive recursion computes the same subproblems again and again",
                "Naive running time: Θ(φⁿ) with φ ≈ 1.618 – exponential!",
                "Idea: solve every subproblem only once and store the result",
            ],
        ),
        (
            "When does DP work?",
            [
                "Optimal substructure: an optimal solution is composed of optimal solutions of subproblems",
                "Overlapping subproblems: the same subproblems occur several times",
                "Difference to divide and conquer: there the subproblems are disjoint",
                "Rule of thumb: number of distinct subproblems × work per subproblem = running time",
            ],
        ),
        (
            "Top-down: memoization",
            [
                "The recursive formulation is kept",
                "Before every call: is the result already in the memo (e.g. a dictionary)?",
                "If yes: return the result, otherwise compute and store it",
                "Only computes the subproblems that are actually needed",
                "Drawback: the recursion depth can become large (stack overflow)",
            ],
        ),
        (
            "Bottom-up: tabulation",
            [
                "Fill a table from the smallest subproblems upwards",
                "Choose the order so that required entries are already computed",
                "No recursion, often less overhead",
                "Memory can often be reduced: Fibonacci only needs the last two values",
                "Memoization vs. bottom-up: same asymptotic running time, the choice depends on taste and context",
            ],
        ),
        (
            "The DP recipe in 4 steps",
            [
                "1. Define the subproblem: what does OPT(i) or OPT(i, w) mean?",
                "2. Set up the recurrence: how does OPT(i) depend on smaller subproblems?",
                "3. Fix base cases and the order of computation",
                "4. Reconstruct the solution: trace the decisions back (backtracking in the table)",
            ],
        ),
        (
            "0/1 knapsack problem",
            [
                "Given: n items with weight wᵢ and value vᵢ, capacity W",
                "Wanted: subset with maximum value and total weight ≤ W",
                "Subproblem: OPT(i, w) = best value using the first i items and capacity w",
                "Recurrence: OPT(i, w) = max(OPT(i−1, w), vᵢ + OPT(i−1, w − wᵢ)) if wᵢ ≤ w",
                "Base case: OPT(0, w) = 0",
            ],
        ),
        (
            "Knapsack: running time",
            [
                "Table with (n+1) × (W+1) entries, each computed in O(1)",
                "Running time Θ(n·W) – pseudo-polynomial!",
                "Polynomial in the numeric value W, but exponential in the input length log W",
                "That is why the knapsack problem is still NP-hard",
            ],
        ),
        (
            "Longest common subsequence (LCS)",
            [
                "Given: strings X = x₁…xₘ and Y = y₁…yₙ",
                "L(i, j) = length of the LCS of x₁…xᵢ and y₁…yⱼ",
                "If xᵢ = yⱼ: L(i, j) = L(i−1, j−1) + 1",
                "Otherwise: L(i, j) = max(L(i−1, j), L(i, j−1))",
                "Running time and memory: Θ(m·n)",
            ],
        ),
        (
            "Typical mistakes with DP",
            [
                "Subproblem defined too vaguely – then the recurrence does not fit",
                "Base cases forgotten or indexed wrongly (off-by-one)",
                "Wrong order of computation in the bottom-up approach",
                "Greedy instead of DP: greedy is not optimal for the 0/1 knapsack!",
            ],
        ),
        (
            "Summary",
            [
                "DP = recursion + storing partial results",
                "Prerequisites: optimal substructure and overlapping subproblems",
                "Top-down (memoization) or bottom-up (table)",
                "Next week: shortest paths in graphs",
            ],
        ),
    ],
}

LECTURE_GRAPHS = {
    "title": "Lecture 6: Shortest Paths",
    "lecture": 6,
    "slides": [
        (
            "Lecture 6: Shortest Paths",
            [
                "Algorithms and Data Structures – Winter 2026/27",
                "Today: Dijkstra, Bellman-Ford, negative edges",
            ],
        ),
        (
            "Problem statement",
            [
                "Directed graph G = (V, E) with edge weights w(u, v)",
                "Wanted: shortest paths from a start vertex s to all vertices",
                "d(v) = length of a shortest path from s to v",
                "Relaxation: if d(u) + w(u, v) < d(v), set d(v) = d(u) + w(u, v)",
            ],
        ),
        (
            "Dijkstra's algorithm",
            [
                "Requirement: all edge weights ≥ 0",
                "Always pick the unvisited vertex with the smallest d(v) (priority queue)",
                "Relax all outgoing edges of this vertex",
                "Running time with a binary heap: O((|V| + |E|) log |V|)",
                "Greedy algorithm: distances that are final never change again",
            ],
        ),
        (
            "Why no negative edges with Dijkstra?",
            [
                "Dijkstra assumes: a vertex that is already final cannot be improved any more",
                "A negative edge can later yield a shorter path to a final vertex",
                "Then Dijkstra returns wrong distances",
            ],
        ),
        (
            "Bellman-Ford",
            [
                "Relax all edges |V| − 1 times",
                "Also works with negative edge weights",
                "Detects negative cycles: if something still improves in round |V|",
                "Running time: O(|V| · |E|)",
                "Bellman-Ford is itself a DP algorithm: d_k(v) = shortest path with ≤ k edges",
            ],
        ),
    ],
}

OLD_EXAM = {
    "title": "Old exam Winter 2025/26 with solutions",
    "pages": [
        (
            "Old exam Algorithms and Data Structures – Winter 2025/26",
            [
                "Working time: 90 minutes. Permitted aids: one handwritten A4 sheet.",
                "Task 1: Running time analysis (15 points)",
                "Task 2: Sorting (15 points)",
                "Task 3: Dynamic programming (25 points)",
                "Task 4: Shortest paths (20 points)",
            ],
        ),
        (
            "Task 1: Running time analysis (15 points)",
            [
                "a) Solve the recurrence T(n) = 4·T(n/2) + n using the master theorem. (8 points)",
                "b) Solve T(n) = 2·T(n/2) + n log n or explain why the master theorem is not directly applicable. (7 points)",
                "Solution a): a = 4, b = 2, n^(log_2 4) = n². f(n) = n = O(n^(2−ε)), case 1, so T(n) = Θ(n²).",
                "Solution b): f(n) = n log n is not polynomially larger than n, case 3 does not apply; the extended version gives Θ(n log² n).",
            ],
        ),
        (
            "Task 2: Sorting (15 points)",
            [
                "a) Run Quicksort with the first element as pivot on [5, 3, 8, 1, 9, 2]. State the partitions. (9 points)",
                "b) Which input leads to the worst-case running time of Quicksort with this pivot? (6 points)",
                "Solution a): Pivot 5: [3, 1, 2] 5 [8, 9]; then pivot 3: [1, 2] 3; pivot 8: 8 [9]. Result [1, 2, 3, 5, 8, 9].",
                "Solution b): An already sorted input, because every partition is empty on one side and n−1 large: Θ(n²).",
            ],
        ),
        (
            "Task 3: Dynamic programming (25 points)",
            [
                "Given are items with (weight, value): (1, 1), (3, 4), (4, 5), (5, 7) and capacity W = 7.",
                "a) Define the subproblem OPT(i, w) and state the recurrence. (7 points)",
                "b) Fill the DP table and determine the optimal value. (8 points)",
                "c) Why is the greedy approach by value/weight not optimal here? (5 points)",
                "d) State the running time and explain the term pseudo-polynomial. (5 points)",
                "Solution a): OPT(i, w) = max(OPT(i−1, w), vᵢ + OPT(i−1, w − wᵢ)) for wᵢ ≤ w, otherwise OPT(i−1, w); OPT(0, w) = 0.",
                "Solution b): Optimal value 9 with the items (3, 4) and (4, 5).",
                "Solution c): Greedy by ratio picks (5, 7) and (1, 1) with value 8 < 9.",
                "Solution d): Θ(n·W); polynomial in the numeric value W, but exponential in the bit length of W.",
            ],
        ),
        (
            "Task 4: Shortest paths (20 points)",
            [
                "Graph: s→a (4), s→b (1), b→a (2), a→c (1), b→c (5).",
                "a) Run Dijkstra from vertex s on this graph and write down the order in which vertices become final. (8 points)",
                "b) Show with an example of three vertices that Dijkstra computes wrong distances with negative edges. (6 points)",
                "c) How does Bellman-Ford detect a negative cycle? (6 points)",
                "Solution a): s (0), b (1), a (3 via b), c (4 via a). Order: s, b, a, c.",
                "Solution b): s→a (2), s→b (3), b→a (−2): Dijkstra makes a final with 2, but the true distance is 1 via b.",
                "Solution c): If after |V| − 1 rounds a relaxation still succeeds in one further round.",
            ],
        ),
    ],
}

EXERCISE_SHEET = {
    "title": "Exercise sheet 6 (graded): Dynamic programming",
    "pages": [
        (
            "Exercise sheet 6 – Dynamic programming (graded submission)",
            [
                "Exercise 6.1: Climbing stairs. You can take 1 or 2 steps at a time. How many ways are there to climb n steps? Set up a recurrence and solve it bottom-up.",
                "Exercise 6.2: Coin change. Given coin values c₁, …, cₖ and an amount B. Determine the minimum number of coins with DP and analyse the running time.",
                "Exercise 6.3: Edit distance. Compute the edit distance between KITTEN and SITTING with a DP table.",
            ],
        ),
    ],
}


# (author, text, days_ago, urgency) – memoization is left out on purpose for the live demo.
DEMO_QUESTIONS = [
    ("anna", "How do I apply the master theorem?", 6, "normal"),
    ("ben", "Which case of the master theorem applies to T(n) = 2T(n/2) + n?", 5, "normal"),
    ("chris", "How do I solve recurrences with the master theorem when f(n) = n log n?", 3, "high"),
    ("anna", "Why does Dijkstra not work with negative edges?", 4, "normal"),
    ("chris", "Dijkstra with negative edge weights returns wrong distances, why?", 2, "normal"),
    ("ben", "Why is the knapsack algorithm pseudo-polynomial?", 2, "high"),
    ("chris", "What exactly does pseudo-polynomial running time mean?", 1, "normal"),
    ("anna", "Why is knapsack NP-hard although the DP running time is n times W?", 1, "high"),
    ("ben", "Is Quicksort stable?", 5, "low"),
]
# (author, cluster question text, comment, days_ago): students discuss a problem on the problem board
DEMO_COMMENTS = [
    ("chris", "pseudo-polynomial", "Same here – I get that it is n·W, but why does W count as exponential?", 1),
    ("anna", "pseudo-polynomial", "Lecture 5, slide 9 says it is about the input length log W. Still confusing.", 0),
    ("ben", "master theorem", "I always mix up case 2 and case 3.", 3),
]
# (author, topic, kind, description, days_ago): problems the analysing agent found earlier
DEMO_PROBLEMS = [
    ("anna", "Knapsack: running time", "gap", "Cannot explain why Θ(n·W) is only pseudo-polynomial.", 1),
    ("ben", "Knapsack: running time", "gap", "Mixes up polynomial in W and polynomial in the input length.", 2),
    ("chris", "Knapsack: running time", "misconception", "Thinks Θ(n·W) proves that knapsack is in P.", 1),
    ("ben", "Master theorem", "misconception", "Uses case 3 when f(n) is only logarithmically larger.", 4),
    ("chris", "Master theorem", "gap", "Does not compare f(n) with n^(log_b a) before picking a case.", 3),
    ("anna", "Why no negative edges with Dijkstra?", "gap", "Unsure why final vertices cannot be improved.", 2),
]


RECORDING_DP = {
    "title": "Recording lecture 5 (transcript)",
    "lecture": 5,
    "text": """[00:00] Good morning everyone, today we talk about dynamic programming.
[01:10] We start with Fibonacci. The naive recursion computes fib of n minus two very often, that explodes exponentially.
[02:30] The idea is very simple: we remember every partial result and never compute it twice.
[04:05] When is this worth it? When we have optimal substructure and overlapping subproblems. With Mergesort the subproblems do not overlap, that is why DP does not help there.
[06:20] Now to the question that comes up every year: memoization or bottom-up?
[06:45] Memoization means: you write down the recursion as usual and put a cache in front of it. That is top-down.
[07:30] Bottom-up means: you fill the table from the smallest subproblems upwards. No recursion, so no stack overflow.
[08:40] Asymptotically both are equally fast. Memoization only computes what is really needed. Bottom-up is usually faster in practice and saves memory if you only keep the last rows.
[10:15] In the exam you may use either, but with bottom-up the order of computation has to be right.
[12:40] Let us move on to the knapsack problem. OPT of i and w is the best value using the first i items and capacity w.
[14:00] The running time is n times W. Careful: that is pseudo-polynomial, because W enters the running time as a number, not the length of the input.
[15:30] That is why knapsack is still NP-hard, even though the table looks so harmless.
[17:10] Finally: greedy by value per weight does not work for the 0/1 knapsack. We will see that in the tutorial.
""",
}
