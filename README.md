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

## 9. Architecture and Tech Stack

### 9.1 Overview

We build the platform as a Dockerized web application with a Python backend and a lightweight JavaScript frontend.

**Technology choices:**
- **Backend:** Python 3.12+ with FastAPI
- **Frontend:** HTML5, CSS3, Vanilla JavaScript
- **API communication:** REST API (JSON), with WebSockets where real-time communication is needed
- **Database:** PostgreSQL
- **Vector database:** ChromaDB or PostgreSQL with pgvector
- **AI integration:** LLM API with structured prompts and agent workflows
- **Document processing:** PyMuPDF, python-pptx
- **Embeddings:** Embedding model for semantic search and clustering
- **Containerization:** Docker and Docker Compose
- **Version control:** Git and GitHub

### 9.2 System Architecture

The application consists of the following components:

1. **Frontend (JavaScript/CSS)**
   - Student interface
   - Lecturer dashboard
   - Course and document management
   - AI tutor chat interface
   - Exercise and hint interface
   - Real-time updates

2. **Backend (Python/FastAPI)**
   - REST API endpoints
   - User and role management
   - Course management
   - Question submission and voting
   - Document upload and processing
   - AI orchestration
   - Approval workflows

3. **AI Services**
   - RAG pipeline for source-grounded answers
   - Question clustering and categorization
   - Source verification agent
   - Learning material generation agent
   - Exercise generation and adaptive hint system

4. **Data Layer**
   - PostgreSQL for users, courses, questions, votes, generated materials and approval states
   - pgvector or ChromaDB for document embeddings and semantic retrieval
   - File storage for uploaded PDFs, PowerPoints and other course materials

### 9.3 Backend Structure

We organize the FastAPI backend into independent modules:

```text
backend/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── routes/
│   │   │   ├── auth.py
│   │   │   ├── courses.py
│   │   │   ├── documents.py
│   │   │   ├── questions.py
│   │   │   ├── tutor.py
│   │   │   ├── dashboard.py
│   │   │   └── materials.py
│   ├── core/
│   │   ├── config.py
│   │   └── security.py
│   ├── models/
│   ├── schemas/
│   ├── services/
│   │   ├── document_processor.py
│   │   ├── rag_service.py
│   │   ├── embedding_service.py
│   │   ├── clustering_service.py
│   │   └── agent_service.py
│   └── database/
│       ├── connection.py
│       └── repositories.py
├── tests/
├── requirements.txt
└── Dockerfile
```

### 9.4 Frontend Structure

We use vanilla JavaScript to keep the frontend lightweight and avoid unnecessary framework overhead during the hackathon.

```text
frontend/
├── index.html
├── pages/
│   ├── student.html
│   ├── lecturer.html
│   └── course.html
├── css/
│   ├── style.css
│   ├── student.css
│   └── lecturer.css
├── js/
│   ├── api.js
│   ├── auth.js
│   ├── student.js
│   ├── lecturer.js
│   ├── tutor.js
│   └── questions.js
├── assets/
└── Dockerfile
```

### 9.5 Docker Architecture

All services run in containers and are orchestrated through Docker Compose.

```text
Project
│
├── frontend        (HTML / CSS / JavaScript)
│
├── backend         (Python / FastAPI)
│
├── database        (PostgreSQL + pgvector)
│
└── storage         (Uploaded course documents)
```

The frontend communicates with the backend through HTTP requests. FastAPI handles business logic and coordinates database operations and AI services.

Docker Compose allows the entire application to be started with one command:

```bash
docker compose up --build
```

### 9.6 AI and RAG Pipeline

The AI functionality is implemented as a collection of backend services:

**Document ingestion:**
1. Lecturer uploads PDF or PPTX files.
2. Backend extracts text and preserves page/slide references.
3. Documents are split into semantically meaningful chunks.
4. Embeddings are generated and stored in the vector database.
5. Extracted metadata is linked to the original document.

**Student question answering:**
1. Student submits a question.
2. RAG service retrieves relevant document chunks.
3. LLM generates an answer using only the retrieved context.
4. Verification step checks whether the answer is supported by the sources.
5. Answer and source references are returned to the frontend.

**Question clustering:**
1. Student questions are embedded.
2. Similar questions are grouped into clusters.
3. Clusters are assigned relevant topics and lecture references.
4. Lecturer dashboard displays the most common knowledge gaps.

**Material generation:**
1. Lecturer selects a question cluster.
2. Agent retrieves relevant lecture material and examples.
3. Agent generates a slide or exercise.
4. Lecturer reviews and edits the result.
5. Approved material becomes available to students.

### 9.7 MVP Implementation Priorities

We implement the system incrementally:

| Priority | Component | Implementation |
|---|---|---|
| 1 | Infrastructure | FastAPI, frontend, Docker |
| 2 | Database | Courses, questions, documents |
| 3 | Document ingestion | PDF/PPTX extraction |
| 4 | AI Tutor | RAG with source references |
| 5 | Student feedback | Questions and upvotes |
| 6 | Lecturer dashboard | Question clustering |
| 7 | Material generation | AI-generated explanatory slide |
| 8 | Approval workflow | Lecturer review and publication |
| 9 | Exercise mode | Generated tasks and graduated hints |

**Architecture principle:** Keep the application as a modular monolith for the hackathon. Separate responsibilities into services and modules, but avoid microservices and unnecessary infrastructure. This makes development, debugging and deployment significantly easier.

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

## 14. Umsetzungsstand

Implementiert als **LernLoop** (Arbeitstitel). Start mit `docker compose up --build -d`, dann http://localhost:8080 (Demo-Zugänge `prof`, `anna`, `ben`, `chris`, Passwort `demo`). Aktueller Stand, Demo-Skript und Architekturübersicht: [STATE.md](STATE.md).
