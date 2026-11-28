# Hackathon-Idee: KI-Lernplattform für die Uni

Arbeitstitel offen.

## 1. Kontext

- Challenge von [Reply](https://www.reply.com).
- Ziel: Uni-Alltag mit KI erleichtern. Für Professoren, Tutoren oder Studierende.
- Gewünscht: innovative Lösung, die es so noch nicht gibt.

## 2. Problem

- Studierende verstehen etwas nicht. Die Frage erreicht den Lehrenden oft nicht, zu spät oder nur von wenigen.
- Lehrende wissen nicht, wo der Kurs gerade hängt. Feedback kommt erst in der Klausur.
- Neues Material erstellen (Slides, Übungen, Klausuren) kostet Lehrende viel Zeit.
- Allgemeine KI-Chats halluzinieren, kennen die Vorlesung nicht und lösen Aufgaben einfach vor. Lerneffekt gering.

## 3. Lösung in einem Satz

Eine Plattform, die Fragen der Studierenden sammelt, für Lehrende auswertet und daraus per Agent passendes Lernmaterial im Stil des Profs erzeugt, plus ein KI-Tutor, der nur auf geprüften Quellen antwortet und Studierende zum Selbstlösen führt.

## 4. Säule 1: Feedback-Loop Studierende → Lehrende

### Studierenden-Seite
- Fragen und Probleme anonym einreichen. Zu Vorlesung, Folie, Aufgabe oder allgemein.
- Direkt an einer Folie oder Aufgabe markieren: "Hier verstehe ich nichts."
- Bestehende Fragen upvoten statt doppelt stellen.

### Was im Hintergrund passiert
- KI gruppiert ähnliche Fragen zu Themen-Clustern.
- Jedes Cluster wird einer Folie, einem Kapitel und einem Lernziel zugeordnet.
- Priorisierung nach Anzahl, Dringlichkeit und Klausurrelevanz.

### Lehrenden-Seite (Dashboard)
- Übersicht: Wo hängt der Kurs gerade? Top-Probleme der Woche.
- Pro Cluster schlägt ein Agent Lösungen vor:
  - Neue oder ergänzende Slides im Stil des Profs (Layout, Notation, Sprache aus der Knowledge Base).
  - Neue Übungsaufgaben auf Basis alter Klausur- und Übungsaufgaben.
  - Komplette Probeklausuren.
  - Kurze Erklärtexte oder FAQ-Einträge.
- Human in the loop: Prof oder Tutor prüft, editiert, bestätigt mit einem Klick. Erst dann sehen Studierende es.

### Knowledge Base der Lehrenden
- Upload: alte Slides, Skripte, Übungsblätter, Altklausuren mit Lösungen, Vorlesungsaufzeichnungen.
- Daraus lernt das System Stil, Notation, Schwierigkeitsniveau und Themenschwerpunkte.

## 5. Säule 2: Verlässlicher KI-Tutor für Studierende

### Keine Halluzinationen
- Antworten nur auf Basis der Kursmaterialien und geprüfter externer Quellen.
- Jede Aussage mit Quelle: "Folie 23, Vorlesung 5".
- Wenn das Material etwas nicht abdeckt: klar sagen statt raten.
- Zweiter Agent prüft die Antwort gegen die Quellen, bevor sie angezeigt wird.

### Sprach-Modus
- Mit der KI sprechen wie mit einem Menschen. Echtzeit, unterbrechbar.
- Fühlt sich an wie eine Sprechstunde.

### Aufgaben-Modus
- KI generiert Übungsaufgaben, die klausurrelevant sind (abgeleitet aus Altklausuren).
- Schwierigkeit passt sich an das Niveau des Studierenden an.
- Gestufte Tipps statt Lösung: Tipp 1 (Richtung), Tipp 2 (Methode), Tipp 3 (erster Schritt), dann erst Lösung.
- Tipps sind kalibriert: nicht zu leicht, nicht zu schwer.

## 6. Weitere Feature-Ideen

### Für Studierende
- **Feynman-Modus**: Studierende erklären der KI ein Thema. Die KI spielt einen verwirrten Kommilitonen, fragt nach und findet Wissenslücken.
- **Mündliche-Prüfung-Simulator**: KI stellt Fragen wie der Prof, per Sprache, mit Feedback danach.
- **Fehleranalyse per Foto**: Handschriftliche Lösung fotografieren. KI findet den Schritt, an dem es falsch wird, ohne die ganze Lösung zu verraten.
- **Wissenslandkarte**: Themen des Kurses als Graph mit Abhängigkeiten. Zeigt, welche Grundlage fehlt, wenn ein Thema nicht klappt.
- **Klausur-Countdown-Lernplan**: Adaptiver Plan bis zum Klausurtermin, basierend auf Lücken und Klausurrelevanz.
- **Karteikarten mit Spaced Repetition**: automatisch aus den Slides erzeugt.
- **Klausurrelevanz-Score** pro Thema aus Altklausuren.
- **"Wo hat der Prof das gesagt?"**: Suche springt zur Stelle in der Aufzeichnung und zur Folie.
- **Erklärung in anderer Form**: einfacher, mit Analogie, als Visualisierung, in der Muttersprache.
- **Lerngruppen-Matching**: Studierende mit sich ergänzenden Stärken und Lücken zusammenbringen.
- **Barrierefreiheit**: Vorlesen, leichte Sprache, Untertitel.

### Für Lehrende und Tutoren
- **Live-Verwirrungs-Signal**: In der Vorlesung anonym "Ich bin raus" drücken. Prof sieht live, wann es kippt.
- **Verständnis-Heatmap** über alle Folien einer Vorlesung.
- **Misconception-Erkennung**: typische Denkfehler aus Fragen und Lösungsversuchen, aggregiert.
- **Tutorium-Generator**: Aus den Problemen der Woche automatisch Tutoriumsblatt plus Ablaufplan für den Tutor.
- **Klausur-Generator mit Abdeckungsmatrix**: zeigt, welche Lernziele und Schwierigkeitsstufen (z. B. nach Bloom) abgedeckt sind.
- **Aufgaben-Varianten**: aus einer Altaufgabe viele Varianten mit Lösung und Bewertungsschema.
- **Wöchentlicher Digest** per Mail: Top-Probleme, vorgeschlagene Materialien, offene Freigaben.
- **Zeitersparnis-Anzeige**: wie viel Arbeit die Agenten übernommen haben.

### Regeln und Integrität
- **Hausaufgaben-Modus**: Für aktuell bewertete Aufgaben gibt die KI nur Hinweise, keine Lösungen. Prof legt das pro Aufgabe fest.
- **Datenschutz**: Fragen anonym, DSGVO-konform, EU-Hosting möglich.
- **LMS-Integration**: Anbindung an [Moodle](https://moodle.org) oder [ILIAS](https://www.ilias.de), z. B. über LTI.

## 7. Was ist neu

- Viele Tools machen nur eine Seite: KI-Tutor für Studierende oder Content-Tool für Lehrende.
- Neu ist der geschlossene Kreislauf: Fragen der Studierenden → Analyse → Agent erzeugt Material im Stil des Profs → Freigabe → zurück an Studierende.
- Ähnliche Produkte existieren in Teilen, z. B. [NotebookLM](https://notebooklm.google) (quellenbasierte Antworten) oder [Khanmigo](https://www.khanmigo.ai) (sokratischer Tutor). Vor dem Pitch prüfen, was es genau schon gibt, und Abgrenzung klar formulieren.

## 8. Nutzer-Flows

### Flow Studierende
1. Kurs öffnen, Folie ansehen.
2. Frage stellen oder Stelle markieren.
3. Sofort quellenbasierte Antwort vom Tutor, per Text oder Sprache.
4. Später: Benachrichtigung, dass der Prof neues Material zum Thema freigegeben hat.

### Flow Lehrende
1. Materialien einmalig hochladen.
2. Dashboard zeigt Problem-Cluster.
3. Agent schlägt Slides, Aufgaben oder Klausur vor.
4. Prüfen, anpassen, freigeben.

## 9. Architektur (Vorschlag, nicht festgelegt)

- Frontend: Web-App mit zwei Rollen (Studierende, Lehrende).
- Ingestion: PDF/PPTX parsen, in Chunks mit Folien-Referenz speichern, Vektor-Datenbank.
- RAG mit Quellenangaben plus Verifier-Agent.
- Clustering der Fragen über Embeddings.
- Agenten für Slide-, Aufgaben- und Klausurgenerierung, mit Stil-Profil aus der Knowledge Base.
- Sprach-Modus über eine Realtime-Voice-API.
- Freigabe-Workflow mit Status: Entwurf, in Prüfung, freigegeben.

## 10. MVP für den Hackathon

Muss:
- Upload von Slides und Altklausuren für einen Beispielkurs.
- Studierende stellen Fragen, Tutor antwortet mit Folien-Quellen.
- Fragen werden geclustert, Dashboard für Lehrende.
- Ein Agent erzeugt aus einem Cluster eine neue Slide im Stil des Profs, mit Freigabe-Button.
- Aufgaben-Modus mit gestuften Tipps.

Kann:
- Sprach-Modus.
- Probeklausur-Generator.
- Feynman-Modus oder Prüfungssimulator.

Später:
- LMS-Integration, Live-Signal in der Vorlesung, Lerngruppen-Matching.

## 11. Demo-Ablauf (ca. 3 Minuten)

1. Prof lädt Slides und Altklausur hoch.
2. Drei Studierende stellen ähnliche Fragen zu einem Thema.
3. Tutor antwortet mit Quelle. Bei einer Frage außerhalb des Materials sagt er das ehrlich.
4. Dashboard zeigt das Cluster. Agent erzeugt eine neue Erklär-Slide im Stil des Profs. Prof gibt frei.
5. Studierende üben mit generierter Aufgabe und gestuften Tipps, kurz per Sprache.

## 12. Risiken

- Halluzinationen trotz RAG. Gegenmaßnahme: Verifier, Quellenpflicht, ehrliches "weiß ich nicht".
- Stil-Kopie der Slides kann im Hackathon-Zeitrahmen schwer sein. Fallback: Template aus den hochgeladenen Folien ableiten.
- Echte Kursdaten und Urheberrecht. Für die Demo eigene oder freie Materialien nutzen.
- Scope zu groß. Strikt am MVP bleiben.

## 13. Offene Fragen

- Name des Produkts?
- Bewertungskriterien von Reply genau? (Innovation, Umsetzung, Pitch, Business-Case?)
- Dauer des Hackathons und Teamgröße?
- Welcher Beispielkurs und welche Materialien für die Demo?
- Tech-Stack und KI-Modell?
- Fokus im Pitch: Lehrende entlasten oder Studierende besser lernen lassen?
