# Clinic Patient Follow-Up & Triage Automation (Project A24)

An API-backed clinic operations prototype with a React staff console, patient reply simulator, SQLite persistence, and a LangGraph follow-up workflow. All included patient data is fictional.

> **Clinical safety:** This is a demonstration and workflow-support system, not a medical device or a substitute for clinical judgment. It does not diagnose or prescribe. Red-flag messages are routed to human review and the patient is told to seek immediate medical care. Validate clinical protocols, privacy, consent, security, and applicable regulatory requirements before any real-world use.

## Architecture

```mermaid
flowchart LR
  Staff[Staff console] --> API[FastAPI REST API]
  Patient[Patient reply simulator] --> API
  API --> DB[(SQLite / SQLAlchemy)]
  API --> Graph[LangGraph workflow]
  Scheduler[APScheduler due-task runner] --> Graph
  Graph --> AI[Structured AI abstraction<br/>mock / OpenAI / Gemini]
  Graph --> DB
  Graph --> Guard{Safety routing}
  Guard -->|Red flag or pain >= 7| Escalate[Urgent SBAR escalation<br/>lock automated replies]
  Guard -->|Low confidence or ambiguous| Handoff[Human review]
  Guard -->|Reschedule| Schedule[Slot proposal]
  Guard -->|Routine| Routine[Routine acknowledgement]
  Escalate --> DB
  Handoff --> DB
  Schedule --> DB
  Routine --> DB
  API --> Audit[Append-only application audit log]
  Audit --> DB
```

The backend owns workflow state and persistence. The frontend reads and mutates state only through the API. Audit entries are append-only through the application ORM; an SQLite file is not tamper-proof against a database administrator. Production compliance deployments should export audit events to access-controlled, write-once storage and implement appropriate identity, authorization, retention, encryption, consent, and monitoring controls. The demo creates tables for a fresh database; it does not migrate an older database file.

## Requirements

- Python 3.11+
- Node.js 20+ and npm

## Run locally (Windows PowerShell)

From the project directory:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m app.seed
uvicorn app.main:app --reload
```

The API is available at `http://localhost:8000`; interactive documentation is at `http://localhost:8000/api/docs`, and health is at `http://localhost:8000/api/health`. The SQLite database is created as `backend/clinic_followup.db`. The app creates its schema on startup; run the seed command to load the fictional demo cohort.

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal. The frontend uses the same-origin `/api` path; Vite proxies it to `http://localhost:8000` during local development. Set `VITE_API_BASE_URL` before starting Vite to use a different API base URL.

## Deploy on Vercel

The root `vercel.json` defines two services: `backend` (FastAPI, rooted at `backend/`) and `frontend` (Vite, rooted at `frontend/`). Requests under `/api/*` are routed to the backend; all other paths go to the frontend. The API docs and health check are under `/api/docs` and `/api/health` so they follow the same public route.

The browser calls the API through the same-origin `/api` path, so there is no service-to-service call and no Vercel service binding. Do not put an internal service URL into `VITE_API_BASE_URL`; Vite embeds that value in browser assets at build time.

Before deploying, configure `DATABASE_URL` in the Vercel project to point to a persistent PostgreSQL service using a `postgresql+psycopg://...` SQLAlchemy URL. The local SQLite file is ephemeral in serverless functions and must not be used for durable patient, task, or audit state. Configure `MOCK_LLM=true` for offline/demo behavior, or set the provider and API key through Vercel environment variables for an approved integration. Seed any initial records through a controlled one-time process after configuring the database; do not seed during frontend or function builds.

The in-process APScheduler is suitable for local development but is not a reliable serverless scheduler: Vercel may start multiple function instances or freeze them between requests. Reliable scheduled follow-ups need an external scheduler/worker or an authenticated Vercel Cron integration; this repository does not configure that trigger.

## AI configuration

The default `.env.example` uses `MOCK_LLM=true`, so outbound messages and triage work without network access or credentials. Outbound check-ins support English and Hindi and include a clinical disclaimer; the copy does not repeat medication instructions. Set `MOCK_LLM=false` and configure the provider and API key only when testing an approved integration. This sends patient message/context to that provider; do not use real patient information unless the provider, agreement, deployment, and data handling have been approved for that purpose. Structured triage is validated against the backend Pydantic schema regardless of provider. The model must not be used to replace clinician review; urgent escalation and low-confidence handoff are enforced by backend routing.

## Evaluation

Use the seeded cohort and the patient simulator to exercise:

1. **Routine recovery:** reports improvement and medication adherence; confirm the reply and metrics update.
2. **Rescheduling:** requests a different appointment time; inspect the scheduling proposal and resulting timeline/audit entries.
3. **Red flag:** reports a high fever with post-operative swelling; verify urgent escalation, SBAR, patient safety message, and automated-reply lock.
4. **Low confidence:** submit an unclear message; verify it is handed to staff rather than guessed at.
5. **Traceability:** compare a patient's timeline, task state, escalation, and audit entries after each action.

Dashboard metrics include follow-up completion, reported medication adherence, no-show recovery, open urgent escalations, and average recorded triage confidence. These are operational indicators, not clinical outcome measures; interpret them with appropriate denominators and human review.
