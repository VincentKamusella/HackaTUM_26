"""Self-written demo course material (no third-party copyright): ADS lectures, an old exam, an exercise sheet."""

LECTURE_SORTING = {
    "title": "Vorlesung 3: Sortieren",
    "lecture": 3,
    "slides": [
        (
            "Vorlesung 3: Sortieren",
            [
                "Algorithmen und Datenstrukturen – WiSe 2026/27",
                "Heute: Mergesort, Quicksort, Untere Schranke",
            ],
        ),
        (
            "Lernziele",
            [
                "Wir können Mergesort und Quicksort ausführen und analysieren",
                "Wir verstehen das Prinzip Teile-und-Herrsche (Divide and Conquer)",
                "Wir kennen die untere Schranke Ω(n log n) für vergleichsbasiertes Sortieren",
            ],
        ),
        (
            "Teile-und-Herrsche",
            [
                "Teile das Problem in kleinere Teilprobleme",
                "Löse die Teilprobleme rekursiv",
                "Kombiniere die Teillösungen zur Gesamtlösung",
                "Laufzeit typischerweise als Rekurrenz: T(n) = a·T(n/b) + f(n)",
            ],
        ),
        (
            "Mergesort",
            [
                "Teile das Array in zwei Hälften",
                "Sortiere beide Hälften rekursiv",
                "Merge: füge zwei sortierte Folgen in O(n) zusammen",
                "Rekurrenz: T(n) = 2·T(n/2) + Θ(n)  ⇒  T(n) = Θ(n log n)",
                "Stabil, aber benötigt Θ(n) zusätzlichen Speicher",
            ],
        ),
        (
            "Master-Theorem",
            [
                "Für T(n) = a·T(n/b) + f(n) mit a ≥ 1, b > 1 vergleiche f(n) mit n^(log_b a)",
                "Fall 1: f(n) = O(n^(log_b a − ε))  ⇒  T(n) = Θ(n^(log_b a))",
                "Fall 2: f(n) = Θ(n^(log_b a))  ⇒  T(n) = Θ(n^(log_b a) · log n)",
                "Fall 3: f(n) = Ω(n^(log_b a + ε)) und Regularität  ⇒  T(n) = Θ(f(n))",
                "Beispiel Mergesort: a = 2, b = 2, f(n) = Θ(n)  ⇒  Fall 2",
            ],
        ),
        (
            "Quicksort",
            [
                "Wähle ein Pivot-Element p",
                "Partitioniere: links alle Elemente ≤ p, rechts alle > p",
                "Sortiere beide Teile rekursiv, kein Merge-Schritt nötig",
                "Best/Average Case: Θ(n log n), Worst Case: Θ(n²) bei schlechtem Pivot",
                "Randomisiertes Pivot: erwartete Laufzeit Θ(n log n)",
            ],
        ),
        (
            "Untere Schranke für vergleichsbasiertes Sortieren",
            [
                "Jeder vergleichsbasierte Algorithmus entspricht einem Entscheidungsbaum",
                "Der Baum braucht mindestens n! Blätter (alle Permutationen)",
                "Höhe ≥ log₂(n!) = Ω(n log n)",
                "Also: Mergesort ist asymptotisch optimal",
            ],
        ),
    ],
}

LECTURE_DP = {
    "title": "Vorlesung 5: Dynamische Programmierung",
    "lecture": 5,
    "slides": [
        (
            "Vorlesung 5: Dynamische Programmierung",
            [
                "Algorithmen und Datenstrukturen – WiSe 2026/27",
                "Heute: Memoization, Bottom-up, Rucksackproblem, LCS",
            ],
        ),
        (
            "Lernziele",
            [
                "Wir erkennen, wann sich dynamische Programmierung (DP) lohnt",
                "Wir stellen eine Rekurrenz für das Teilproblem auf",
                "Wir implementieren DP top-down (Memoization) und bottom-up (Tabelle)",
                "Wir analysieren Laufzeit und Speicherbedarf von DP-Algorithmen",
            ],
        ),
        (
            "Motivation: Fibonacci",
            [
                "fib(n) = fib(n−1) + fib(n−2), fib(0) = 0, fib(1) = 1",
                "Naive Rekursion berechnet dieselben Teilprobleme immer wieder",
                "Laufzeit naiv: Θ(φⁿ) mit φ ≈ 1,618 – exponentiell!",
                "Idee: Jedes Teilproblem nur einmal lösen und das Ergebnis speichern",
            ],
        ),
        (
            "Wann funktioniert DP?",
            [
                "Optimale Teilstruktur: Eine optimale Lösung setzt sich aus optimalen Lösungen von Teilproblemen zusammen",
                "Überlappende Teilprobleme: Dieselben Teilprobleme tauchen mehrfach auf",
                "Unterschied zu Teile-und-Herrsche: dort sind die Teilprobleme disjunkt",
                "Faustregel: Anzahl verschiedener Teilprobleme × Aufwand pro Teilproblem = Laufzeit",
            ],
        ),
        (
            "Top-down: Memoization",
            [
                "Rekursive Formulierung bleibt erhalten",
                "Vor jedem Aufruf: Ist das Ergebnis schon im Memo (z. B. Dictionary)?",
                "Falls ja: Ergebnis zurückgeben, sonst berechnen und speichern",
                "Berechnet nur die Teilprobleme, die wirklich gebraucht werden",
                "Nachteil: Rekursionstiefe kann groß werden (Stack Overflow)",
            ],
        ),
        (
            "Bottom-up: Tabellierung",
            [
                "Fülle eine Tabelle von den kleinsten Teilproblemen aufwärts",
                "Reihenfolge so wählen, dass benötigte Einträge schon berechnet sind",
                "Keine Rekursion, oft weniger Overhead",
                "Speicher lässt sich oft reduzieren: Fibonacci braucht nur die letzten zwei Werte",
                "Memoization vs. Bottom-up: gleiche asymptotische Laufzeit, Wahl ist Geschmack und Kontext",
            ],
        ),
        (
            "Die DP-Rezeptur in 4 Schritten",
            [
                "1. Teilproblem definieren: Was bedeutet OPT(i) bzw. OPT(i, w)?",
                "2. Rekurrenz aufstellen: Wie hängt OPT(i) von kleineren Teilproblemen ab?",
                "3. Basisfälle und Berechnungsreihenfolge festlegen",
                "4. Lösung rekonstruieren: Entscheidungen zurückverfolgen (Backtracking in der Tabelle)",
            ],
        ),
        (
            "0/1-Rucksackproblem",
            [
                "Gegeben: n Gegenstände mit Gewicht wᵢ und Wert vᵢ, Kapazität W",
                "Gesucht: Teilmenge mit maximalem Wert und Gesamtgewicht ≤ W",
                "Teilproblem: OPT(i, w) = bester Wert mit den ersten i Gegenständen und Kapazität w",
                "Rekurrenz: OPT(i, w) = max(OPT(i−1, w), vᵢ + OPT(i−1, w − wᵢ)) falls wᵢ ≤ w",
                "Basisfall: OPT(0, w) = 0",
            ],
        ),
        (
            "Rucksack: Laufzeit",
            [
                "Tabelle mit (n+1) × (W+1) Einträgen, jeder in O(1) berechnet",
                "Laufzeit Θ(n·W) – pseudopolynomiell!",
                "Polynomiell im Zahlenwert W, aber exponentiell in der Eingabelänge log W",
                "Deshalb ist das Rucksackproblem trotzdem NP-schwer",
            ],
        ),
        (
            "Längste gemeinsame Teilfolge (LCS)",
            [
                "Gegeben: Strings X = x₁…xₘ und Y = y₁…yₙ",
                "L(i, j) = Länge der LCS von x₁…xᵢ und y₁…yⱼ",
                "Falls xᵢ = yⱼ: L(i, j) = L(i−1, j−1) + 1",
                "Sonst: L(i, j) = max(L(i−1, j), L(i, j−1))",
                "Laufzeit und Speicher: Θ(m·n)",
            ],
        ),
        (
            "Typische Fehler bei DP",
            [
                "Teilproblem zu ungenau definiert – dann passt die Rekurrenz nicht",
                "Basisfälle vergessen oder falsch indiziert (Off-by-one)",
                "Falsche Berechnungsreihenfolge im Bottom-up-Ansatz",
                "Greedy statt DP: Greedy ist beim 0/1-Rucksack nicht optimal!",
            ],
        ),
        (
            "Zusammenfassung",
            [
                "DP = Rekursion + Speichern von Teilergebnissen",
                "Voraussetzungen: optimale Teilstruktur und überlappende Teilprobleme",
                "Top-down (Memoization) oder Bottom-up (Tabelle)",
                "Nächste Woche: Kürzeste Wege in Graphen",
            ],
        ),
    ],
}

LECTURE_GRAPHS = {
    "title": "Vorlesung 6: Kürzeste Wege",
    "lecture": 6,
    "slides": [
        (
            "Vorlesung 6: Kürzeste Wege",
            [
                "Algorithmen und Datenstrukturen – WiSe 2026/27",
                "Heute: Dijkstra, Bellman-Ford, negative Kanten",
            ],
        ),
        (
            "Problemstellung",
            [
                "Gerichteter Graph G = (V, E) mit Kantengewichten w(u, v)",
                "Gesucht: kürzeste Wege von einem Startknoten s zu allen Knoten",
                "d(v) = Länge eines kürzesten Weges von s nach v",
                "Relaxation: falls d(u) + w(u, v) < d(v), setze d(v) = d(u) + w(u, v)",
            ],
        ),
        (
            "Dijkstra-Algorithmus",
            [
                "Voraussetzung: alle Kantengewichte ≥ 0",
                "Wähle stets den unbesuchten Knoten mit kleinstem d(v) (Prioritätswarteschlange)",
                "Relaxiere alle ausgehenden Kanten dieses Knotens",
                "Laufzeit mit Binärheap: O((|V| + |E|) log |V|)",
                "Greedy-Algorithmus: einmal festgelegte Distanzen ändern sich nicht mehr",
            ],
        ),
        (
            "Warum keine negativen Kanten bei Dijkstra?",
            [
                "Dijkstra nimmt an: ein bereits fertiger Knoten kann nicht mehr verbessert werden",
                "Eine negative Kante kann später einen kürzeren Weg zu einem fertigen Knoten liefern",
                "Dann liefert Dijkstra falsche Distanzen",
            ],
        ),
        (
            "Bellman-Ford",
            [
                "Relaxiere alle Kanten |V| − 1 mal",
                "Funktioniert auch mit negativen Kantengewichten",
                "Erkennt negative Zyklen: Wenn sich in Runde |V| noch etwas verbessert",
                "Laufzeit: O(|V| · |E|)",
                "Bellman-Ford ist selbst ein DP-Algorithmus: d_k(v) = kürzester Weg mit ≤ k Kanten",
            ],
        ),
    ],
}

OLD_EXAM = {
    "title": "Altklausur WiSe 2025/26 mit Lösungen",
    "pages": [
        (
            "Altklausur Algorithmen und Datenstrukturen – WiSe 2025/26",
            [
                "Bearbeitungszeit: 90 Minuten. Erlaubte Hilfsmittel: ein handbeschriebenes A4-Blatt.",
                "Aufgabe 1: Laufzeitanalyse (15 Punkte)",
                "Aufgabe 2: Sortieren (15 Punkte)",
                "Aufgabe 3: Dynamische Programmierung (25 Punkte)",
                "Aufgabe 4: Kürzeste Wege (20 Punkte)",
            ],
        ),
        (
            "Aufgabe 1: Laufzeitanalyse (15 Punkte)",
            [
                "a) Lösen Sie die Rekurrenz T(n) = 4·T(n/2) + n mit dem Master-Theorem.",
                "b) Lösen Sie T(n) = 2·T(n/2) + n log n oder begründen Sie, warum das Master-Theorem nicht direkt anwendbar ist.",
                "Lösung a): a = 4, b = 2, n^(log_2 4) = n². f(n) = n = O(n^(2−ε)), Fall 1, also T(n) = Θ(n²).",
                "Lösung b): f(n) = n log n ist nicht polynomiell größer als n, Fall 3 greift nicht; erweiterte Version liefert Θ(n log² n).",
            ],
        ),
        (
            "Aufgabe 2: Sortieren (15 Punkte)",
            [
                "a) Führen Sie Quicksort mit dem ersten Element als Pivot auf [5, 3, 8, 1, 9, 2] aus. Geben Sie die Partitionen an.",
                "b) Welche Eingabe führt zur Worst-Case-Laufzeit von Quicksort mit diesem Pivot?",
                "Lösung a): Pivot 5: [3, 1, 2] 5 [8, 9]; dann Pivot 3: [1, 2] 3; Pivot 8: 8 [9]. Ergebnis [1, 2, 3, 5, 8, 9].",
                "Lösung b): Eine bereits sortierte Eingabe, da jede Partition leer und n−1 groß ist: Θ(n²).",
            ],
        ),
        (
            "Aufgabe 3: Dynamische Programmierung (25 Punkte)",
            [
                "Gegeben sind Gegenstände mit (Gewicht, Wert): (1, 1), (3, 4), (4, 5), (5, 7) und Kapazität W = 7.",
                "a) Definieren Sie das Teilproblem OPT(i, w) und geben Sie die Rekurrenz an.",
                "b) Füllen Sie die DP-Tabelle und bestimmen Sie den optimalen Wert.",
                "c) Warum ist der Greedy-Ansatz nach Wert/Gewicht hier nicht optimal?",
                "d) Geben Sie die Laufzeit an und erklären Sie den Begriff pseudopolynomiell.",
                "Lösung a): OPT(i, w) = max(OPT(i−1, w), vᵢ + OPT(i−1, w − wᵢ)) für wᵢ ≤ w, sonst OPT(i−1, w); OPT(0, w) = 0.",
                "Lösung b): Optimaler Wert 9 mit den Gegenständen (3, 4) und (4, 5).",
                "Lösung c): Greedy nach Verhältnis wählt (5, 7) und (1, 1) mit Wert 8 < 9.",
                "Lösung d): Θ(n·W); polynomiell im Zahlenwert W, aber exponentiell in der Bitlänge von W.",
            ],
        ),
        (
            "Aufgabe 4: Kürzeste Wege (20 Punkte)",
            [
                "a) Führen Sie Dijkstra ab Knoten s auf dem gegebenen Graphen aus und notieren Sie die Reihenfolge der fertigen Knoten.",
                "b) Zeigen Sie an einem Beispiel mit drei Knoten, dass Dijkstra mit negativen Kanten falsch rechnet.",
                "c) Wie erkennt Bellman-Ford einen negativen Zyklus?",
                "Lösung c): Wenn nach |V| − 1 Runden in einer weiteren Runde noch eine Relaxation erfolgreich ist.",
            ],
        ),
    ],
}

EXERCISE_SHEET = {
    "title": "Übungsblatt 6 (bewertet): Dynamische Programmierung",
    "pages": [
        (
            "Übungsblatt 6 – Dynamische Programmierung (Abgabe bewertet)",
            [
                "Aufgabe 6.1: Treppensteigen. Sie können 1 oder 2 Stufen auf einmal nehmen. Wie viele Möglichkeiten gibt es, n Stufen zu steigen? Stellen Sie eine Rekurrenz auf und lösen Sie sie bottom-up.",
                "Aufgabe 6.2: Münzwechsel. Gegeben Münzwerte c₁, …, cₖ und Betrag B. Bestimmen Sie die minimale Anzahl Münzen mit DP und analysieren Sie die Laufzeit.",
                "Aufgabe 6.3: Edit-Distanz. Berechnen Sie die Edit-Distanz zwischen KATZE und SATZ mit einer DP-Tabelle.",
            ],
        ),
    ],
}


# (author, text, days_ago, urgency, voters) – memoization is left out on purpose for the live demo.
DEMO_QUESTIONS = [
    ("anna", "Wie wende ich das Master-Theorem an?", 6, "normal", ["ben", "chris"]),
    ("ben", "Welcher Fall vom Master-Theorem gilt bei T(n) = 2T(n/2) + n?", 5, "normal", ["anna"]),
    ("chris", "Wie löse ich Rekurrenzen mit dem Master-Theorem, wenn f(n) = n log n ist?", 3, "high", []),
    ("anna", "Warum funktioniert Dijkstra nicht mit negativen Kanten?", 4, "normal", ["chris"]),
    ("chris", "Dijkstra mit negativen Kantengewichten liefert falsche Distanzen, warum?", 2, "normal", []),
    ("ben", "Warum ist der Rucksack-Algorithmus pseudopolynomiell?", 2, "high", ["anna", "chris"]),
    ("chris", "Was heißt pseudopolynomielle Laufzeit genau?", 1, "normal", ["ben"]),
    ("anna", "Wieso ist Rucksack NP-schwer, obwohl die DP-Laufzeit n mal W ist?", 1, "high", []),
    ("ben", "Ist Quicksort stabil?", 5, "low", []),
]
# (author, lecture_number, slide, days_ago)
DEMO_MARKERS = [
    ("anna", 5, 9, 1),
    ("ben", 5, 9, 1),
    ("chris", 5, 9, 0),
    ("ben", 3, 5, 4),
    ("chris", 3, 5, 3),
    ("anna", 6, 4, 2),
]


RECORDING_DP = {
    "title": "Aufzeichnung Vorlesung 5 (Transkript)",
    "lecture": 5,
    "text": """[00:00] Guten Morgen zusammen, heute geht es um dynamische Programmierung.
[01:10] Wir starten mit Fibonacci. Die naive Rekursion berechnet fib von n minus zwei sehr oft, das explodiert exponentiell.
[02:30] Die Idee ist ganz einfach: Wir merken uns jedes Teilergebnis und rechnen es nie zweimal aus.
[04:05] Wann lohnt sich das? Wenn wir optimale Teilstruktur und überlappende Teilprobleme haben. Bei Mergesort überlappen die Teilprobleme nicht, deshalb hilft DP dort nichts.
[06:20] Jetzt zur Frage, die jedes Jahr kommt: Memoization oder Bottom-up?
[06:45] Memoization heißt: Sie schreiben die Rekursion ganz normal hin und legen davor einen Cache. Das ist top-down.
[07:30] Bottom-up heißt: Sie füllen die Tabelle von den kleinsten Teilproblemen nach oben. Keine Rekursion, also kein Stack Overflow.
[08:40] Asymptotisch sind beide gleich schnell. Memoization rechnet nur, was wirklich gebraucht wird. Bottom-up ist meist schneller in der Praxis und spart Speicher, wenn Sie nur die letzten Zeilen behalten.
[10:15] In der Klausur dürfen Sie beides verwenden, aber die Berechnungsreihenfolge muss bei Bottom-up stimmen.
[12:40] Kommen wir zum Rucksackproblem. OPT von i und w ist der beste Wert mit den ersten i Gegenständen und Kapazität w.
[14:00] Die Laufzeit ist n mal W. Achtung: Das ist pseudopolynomiell, weil W als Zahl in die Laufzeit eingeht, nicht die Länge der Eingabe.
[15:30] Deshalb ist der Rucksack trotzdem NP-schwer, obwohl die Tabelle so harmlos aussieht.
[17:10] Zum Schluss: Greedy nach Wert pro Gewicht funktioniert beim 0/1-Rucksack nicht. Das sehen wir in der Übung.
""",
}
