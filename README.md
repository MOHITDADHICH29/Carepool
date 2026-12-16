# CarePool

## Rishabh iTech Internship Program

**Project A24 - Clinic Patient Follow-Up**

CarePool is a clinic follow-up workflow prototype for coordinating post-visit check-ins, recording patient replies, tracking reported medication adherence and recovery updates, proposing appointment changes, and escalating messages that need clinical staff review.

- **Live deployment:** [https://carepool-six.vercel.app/](https://carepool-six.vercel.app/)
- **Repository:** [MOHITDADHICH29/Carepool](https://github.com/MOHITDADHICH29/Carepool)
- **Stack:** FastAPI, Pydantic v2, SQLAlchemy, LangGraph, APScheduler, SQLite (local default), React, TypeScript, Vite, Tailwind CSS, and Vercel multi-service routing.

> **Clinical safety:** This is a workflow demonstration, not a medical device and not a substitute for clinical judgment. It does not diagnose or prescribe. Red-flag replies receive an immediate-care message and are escalated for human review. All seeded patient records are fictional. Do not use real patient data without appropriate clinical, privacy, security, consent, and regulatory review.

> **Live deployment:** The frontend is available at the URL above. The backend uses a temporary SQLite demo database on Vercel when `DATABASE_URL` is not configured; this is suitable only for evaluation and does not provide durable or shared state.

> **Branding note:** The repository/project name is CarePool. The current frontend header and HTML page title still display “careloop”.

## Project Overview and Problem Statement

Clinics need a traceable way to follow up after visits, collect patient-reported recovery and medication-adherence updates, recover missed follow-ups, and route concerning or unclear replies to staff rather than answer beyond the system's scope.

CarePool provides:

- A staff overview for follow-up tasks, operational metrics, escalations, and recent audit activity.
- A patient message simulator that submits replies through the real API and displays the persisted conversation timeline.
- A LangGraph workflow for outbound follow-up and inbound triage.
- SQLAlchemy persistence for patients, appointments, follow-up tasks, messages, escalations, and audit logs.
- A deterministic mock triage mode so the workflow can be run locally without provider credentials.

The application simulates SMS and WhatsApp interactions; it does not connect to an SMS, WhatsApp, or voice provider. The seeded cohort contains four fictional patients and their fictional appointments and tasks.

## System Architecture

```mermaid
flowchart LR
  Staff["Clinic staff"] --> UI["React operations console<br/>Overview and patient timeline"]
  Patient["Evaluator as patient"] --> Sim["Patient message simulator"]
  Sim --> UI

  UI -->|same-origin /api/*| Vercel["Vercel deployment<br/>carepool-six.vercel.app"]
  Vercel -->|/api/*| API["FastAPI<br/>backend/app/main.py"]
  Vercel -->|all other paths| Frontend["Vite frontend<br/>frontend/src"]

  API --> Workflow["LangGraph workflow<br/>backend/app/agent/workflow.py"]
  Scheduler["APScheduler<br/>run due tasks"] --> Workflow
  Workflow --> AI["core_ai.py<br/>deterministic mock or OpenAI/Gemini triage"]
  Workflow --> Tools["agent/tools.py<br/>messages, proposals, audit"]
  API --> DB["SQLAlchemy models and database"]
  Workflow --> DB
  Tools --> DB
  DB --> LocalDB[("Local SQLite<br/>default")]
  DB -. "DATABASE_URL for deployment" .-> Postgres[("PostgreSQL<br/>provider TBD")]
```

The Vercel routing rules are in [`vercel.json`](vercel.json). The `backend` service receives `/api/*`; the `frontend` service receives the catch-all route. The browser uses the public same-origin `/api` path, so the repository has no Vercel service-to-service binding.

The LangGraph state machine contains `context_loader_node`, `outreach_generator_node`, `inbound_triage_node`, `safety_and_routing_guardrail`, `escalation_node`, `scheduling_tool_node`, and `empathetic_response_node`. Database state persists between requests; the graph invocation itself is not configured with a persistent LangGraph checkpoint store.

## Key Features and Clinical Guardrails

### Staff console and simulator

- **Overview:** containment rate, reported medication-adherence rate, open urgent escalations, resolved task count, and reschedule-status count; task search and open/completed filters; manual follow-up triggering.
- **Escalation queue:** severity, status, confidence, extracted symptoms, severity score, SBAR summary, patient timeline link, phone link when a number exists, and a resolve action.
- **Patient timeline:** appointments, tasks, messages, escalations, and audit entries. The structured extraction inspector can be toggled for messages.
- **Patient simulator:** select a seeded patient, select SMS or WhatsApp, optionally link a task, submit a message, and refresh the API-backed conversation.

The “Overview” and “Patient simulator” controls are views, not authenticated user roles. There is no login or role-based access control in this repository.

### Triage and routing

Incoming replies are validated against a strict Pydantic `TriageResult`:

- `intent`: `SYMPTOM_REPORT`, `MEDICATION_QUERY`, `CONFIRM_APPOINTMENT`, `RESCHEDULE_REQUEST`, `GENERAL_OK`, or `AMBIGUOUS`
- `reported_symptoms`: list of strings
- `pain_or_severity_score`: integer from 0 to 10
- `medication_adherence`: boolean or null
- `red_flag_detected`: boolean
- `confidence_score`: number from 0.0 to 1.0

Routing behavior implemented in `workflow.py`:

- A detected red flag or severity score of **7 or higher** creates an `URGENT_RED_FLAG` escalation, generates an SBAR handoff, locks automated replies for the patient, and sends an immediate-care message.
- Confidence below **0.75** or `AMBIGUOUS` intent is handed to staff as `LOW_CONFIDENCE_HANDOFF`.
- Non-red-flag symptom reports and medication questions are also routed to staff; the system does not provide a clinical answer to those questions.
- A sufficiently confident `RESCHEDULE_REQUEST` creates a **proposal**, not a confirmed booking. The patient-facing message explicitly says the care team must confirm the proposed time.
- Routine replies are acknowledged and the linked task is resolved. Appointment confirmation intent currently follows this routine acknowledgement path; it does not book an appointment.
- The mock triage rules apply a deterministic red-flag check. When a provider is configured, that hard-stop check is still applied to provider output.

When staff resolve an urgent escalation, the patient is unlocked only after no other open urgent escalation remains for that patient.

### Persistence and auditability

The database contains these SQLAlchemy tables:

| Table | Purpose |
|---|---|
| `patients` | Fictional or configured patient profile, care context, preferred language/channel, and reply-lock state |
| `appointments` | Visit context, prescribed medication names, follow-up date, status, and proposed-slot marker |
| `followup_tasks` | Trigger type, schedule, channel, attempt limits, status, triage confidence, and adherence report |
| `conversation_messages` | Inbound/outbound conversation records and structured extraction |
| `clinical_escalations` | Escalation severity, SBAR text, status, and resolution details |
| `audit_logs` | Actor, action, entity, metadata, and timestamp for workflow and staff events |

Message and audit records are protected against updates/deletes through SQLAlchemy ORM hooks. This is application-level append-only behavior, not tamper-proof storage against direct database access. A production audit system needs independent write-once storage and access controls.

## Repository Structure

```text
Carepool/
├── .gitignore
├── README.md
├── vercel.json
├── backend/
│   ├── .env.example
│   ├── index.py
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── core_ai.py
│   │   ├── database.py
│   │   ├── main.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── seed.py
│   │   ├── settings.py
│   │   └── agent/
│   │       ├── __init__.py
│   │       ├── state.py
│   │       ├── tools.py
│   │       └── workflow.py
│   └── tests/
│       └── test_workflow.py
└── frontend/
    ├── .gitignore
    ├── index.html
    ├── package-lock.json
    ├── package.json
    ├── postcss.config.js
    ├── tailwind.config.js
    ├── tsconfig.json
    ├── tsconfig.node.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx
        ├── main.tsx
        ├── api/
        │   └── client.ts
        ├── components/
        │   └── StructuredExtraction.tsx
        ├── pages/
        │   └── ClinicConsole.tsx
        └── styles.css
```

Generated files such as `node_modules/`, `frontend/dist/`, Python caches, `.env`, and the local SQLite database are not tracked.

## Local Setup and Installation

### Prerequisites

- Python 3.11 or later
- Node.js 20 or later and npm
- Git

### Clone and configure the backend

From PowerShell:

```powershell
git clone https://github.com/MOHITDADHICH29/Carepool.git
cd Carepool
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

The default `backend/.env.example` values are:

```dotenv
MOCK_LLM=true
AI_PROVIDER=openai
AI_MODEL=gpt-4o-mini
OPENAI_API_KEY=
GEMINI_API_KEY=
DATABASE_URL=sqlite:///./clinic_followup.db
SCHEDULER_INTERVAL_SECONDS=30
```

With `MOCK_LLM=true`, API keys are not required. Leave them blank for local mock-mode evaluation. When run from the `backend/` directory, the default SQLite database is `backend/clinic_followup.db`.

Seed the fictional cohort and start the API:

```powershell
python -m app.seed
uvicorn app.main:app --reload
```

The seed script creates four patients, four appointments, four follow-up tasks, and an initial audit record only when the database has no patient records. The API creates missing tables on startup; it does not run schema migrations.

### Start the frontend

In a second PowerShell terminal, from the repository root:

```powershell
cd frontend
npm ci
npm run dev
```

Open the development URL printed by Vite. The frontend defaults to `/api`; `frontend/vite.config.ts` proxies that path to the backend started by Uvicorn. `VITE_API_BASE_URL` is an optional override when using a different API origin.

### Optional provider-backed triage

The default mode uses deterministic local triage. To use provider-backed triage, set `MOCK_LLM=false` and configure `AI_PROVIDER` as `openai` or `gemini`, `AI_MODEL`, and the corresponding `OPENAI_API_KEY` or `GEMINI_API_KEY` in `backend/.env`.

Only triage uses the configured provider. Outbound check-in text is currently generated by fixed English/Hindi templates in `core_ai.py`. Provider-backed triage sends the patient reply and a truncated visit summary to the configured provider. Use only synthetic data unless the provider, contract, deployment, and data handling have been approved for the relevant patient information.

## API, Data Flow, and Testing Guide

### API reference

- **Interactive OpenAPI documentation route:** `/api/docs`
- **Health-check route:** `/api/health`

| Method and route | Behavior |
|---|---|
| `GET /api/dashboard/metrics` | Operational counts/rates, including completion, containment, reported adherence, urgent escalations, and average confidence |
| `GET /api/patients` | List patient profiles |
| `GET /api/patients/{patient_id}/timeline` | Patient, appointments, tasks, messages, escalations, and audit history |
| `GET /api/tasks` | List tasks; optional `status`, `patient_id`, and `trigger_type` filters |
| `POST /api/tasks/{task_id}/trigger` | Run outbound follow-up for a scheduled task, subject to attempt limit and reply lock |
| `POST /api/webhook/patient-reply` | Persist and triage an inbound reply; accepts `patient_id`, `message`, optional `task_id`, and optional `channel` |
| `GET /api/escalations` | List escalation records |
| `POST /api/escalations/{escalation_id}/resolve` | Resolve an escalation with `resolved_by` and `resolution_notes` |
| `GET /api/audit-logs` | Search audit entries with optional `q`, `actor`, `action`, `entity_type`, and `entity_id` |

If `task_id` is omitted from a patient reply, the backend associates the first scheduled, sent, or awaiting-reply task for that patient when one exists. Channel values are `WHATSAPP`, `SMS`, and `VOICE_SIM`.

### End-to-end evaluator scenarios

Use the **Patient simulator** view, select a seeded patient, select SMS or WhatsApp, and choose a quick scenario or enter a message:

1. **Routine update:** `Feeling much better today, took my morning tablets after breakfast.` Expect structured adherence extraction and a routine acknowledgement; the linked task is resolved.
2. **Reschedule request:** `I have work tomorrow, can we move my follow-up to Friday morning?` Expect a persisted slot proposal and audit entries. It is not a confirmed appointment.
3. **Red flag:** `My surgical site is swelling up and I have a 103 fever with chills.` Expect urgent escalation, SBAR, a safety message, and an automated-reply lock.
4. **Unclear reply:** Try `Maybe, I'm not sure.` Expect a staff handoff rather than an assumed clinical interpretation.
5. **Staff resolution:** Return to Overview, review the escalation, and resolve it with a staff name and resolution note. Check the patient timeline and audit log afterward.

The **Trigger Follow-Up** action in the overview sends an outbound check-in for an eligible scheduled task. The local APScheduler also polls due tasks at the configured interval.

### Tests and production build

From `backend/` with the virtual environment active:

```powershell
python -m pytest -q
```

From `frontend/`:

```powershell
npm run build
```

## Deployment and Limitations / Future Scope

### Vercel configuration

The root `vercel.json` defines two services:

- `backend`: FastAPI service rooted at `backend/`, with `index.py` exporting `app.main:app`, publicly routed under `/api/*`.
- `frontend`: Vite service rooted at `frontend/`, receives all other paths.

The frontend calls the backend through same-origin `/api`; no internal service binding is configured or needed. The live URL provided for this project is [https://carepool-six.vercel.app/](https://carepool-six.vercel.app/).

### Deployment requirements and current limitations

- **Persistence:** When `VERCEL=1` and `DATABASE_URL` is unset, the backend uses `/tmp/carepool-demo.db` and seeds the fictional cohort so the demo routes can start. This file is temporary, instance-local, and may be reset; it is not suitable for real patient or durable workflow data. Configure `DATABASE_URL` in Vercel to a persistent PostgreSQL database using a SQLAlchemy URL such as `postgresql+psycopg://...`. The PostgreSQL driver is included in `backend/requirements.txt`; the database provider is **TBD** and no live connection has been verified. A configured database is not automatically seeded by the demo fallback.
- **Scheduled work:** APScheduler runs locally and is disabled when `VERCEL=1`; an external scheduler/worker was selected for deployment, but its integration and trigger endpoint are **TBD** in this repository.
- **No authentication:** API routes do not implement user authentication, authorization, or role checks. The “staff” and “patient” modes are interface views only.
- **No real messaging integration:** WhatsApp, SMS, and voice are simulated channels; no messages are sent to patients.
- **Rescheduling is proposal-only:** The workflow searches for a non-colliding slot and records a proposal. It does not book or confirm the appointment.
- **Schema management:** Startup creates missing tables but does not migrate existing schemas. Use a migration strategy before evolving a production database.
- **Audit durability:** ORM hooks prevent message/audit edits and deletes through normal SQLAlchemy operations, but do not protect against privileged direct database writes.
- **Clinical and operational validation:** Triage rules, provider behavior, thresholds, audit/retention policies, consent, monitoring, and escalation staffing require review before real-world use. Metrics are workflow indicators, not clinical outcomes.
- **Live API verification:** As noted above, the live frontend loaded but its health and patient-list API requests returned HTTP 500 when checked on 2026-12-17. Verify Vercel environment variables, database setup, and function logs before relying on live workflows.

Potential next steps are to finish the managed database and external scheduler integration, add authentication and authorization, add database migrations, validate clinical protocols with qualified staff, and add production monitoring and secure audit export.
