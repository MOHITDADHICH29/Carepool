from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, delete, inspect, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.tools import _requested_slot, append_message, audit
from app.agent.workflow import context_loader_node, run_inbound, run_outreach
from app.core_ai import generate_outreach, triage_patient_reply
from app.database import Base
from app.main import dashboard_metrics, resolve_escalation
from app.models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    Escalation,
    EscalationSeverity,
    FollowUpTask,
    Message,
    MessageSender,
    Patient,
    TaskStatus,
    TriggerType,
)
from app.schemas import PatientOut, ResolveEscalationIn, TriageIntent, TriageResult
from app.settings import Settings, VERCEL_DEMO_DATABASE_URL


def test_vercel_settings_default_to_ephemeral_demo_database(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert Settings(_env_file=None).database_url == VERCEL_DEMO_DATABASE_URL


def test_vercel_settings_redirect_sqlite_database_to_writable_location(monkeypatch):
    monkeypatch.setenv("VERCEL_ENV", "production")

    assert (
        Settings(database_url="sqlite:///./clinic_followup.db", _env_file=None).database_url
        == VERCEL_DEMO_DATABASE_URL
    )


def test_vercel_demo_runtime_seeds_and_serves_api_without_scheduler(monkeypatch):
    from fastapi.testclient import TestClient

    from app import database, main

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    previous_engine = database.engine
    database.engine = engine
    database.SessionLocal.configure(bind=engine)
    monkeypatch.setattr(main.settings, "database_url", "sqlite://")
    monkeypatch.setattr(main, "VERCEL_DEMO_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(main, "is_vercel_runtime", lambda: True)
    monkeypatch.setattr(main.scheduler, "start", lambda: pytest.fail("scheduler must not start on Vercel"))

    try:
        with TestClient(main.app) as client:
            assert client.get("/api/health").json() == {"status": "ok"}
            assert len(client.get("/api/patients").json()) == 4
            assert len(client.get("/api/tasks").json()) == 4
    finally:
        database.engine = previous_engine
        database.SessionLocal.configure(bind=previous_engine)
        engine.dispose()


def test_vercel_entrypoint_exports_fastapi_app():
    import index
    from app.main import app

    assert index.app is app



@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        patient = Patient(
            full_name="Fictional Patient",
            age=46,
            gender="Not specified",
            preferred_language="English",
            condition_category="Routine follow-up",
            risk_tier="LOW",
            visit_summary="Internal note which must not be sent as advice.",
            preferred_channel="WHATSAPP",
        )
        session.add(patient)
        session.flush()
        appointment = Appointment(
            patient_id=patient.id,
            doctor_name="Dr. Example",
            department="Primary care",
            visit_date=datetime.now(timezone.utc) + timedelta(days=14),
            visit_summary=patient.visit_summary,
            prescribed_meds=[],
            followup_due_date=datetime.now(timezone.utc) + timedelta(days=2),
            status=AppointmentStatus.FOLLOWUP_PENDING,
        )
        session.add(appointment)
        session.flush()
        task = FollowUpTask(
            patient_id=patient.id,
            appointment_id=appointment.id,
            title="Check-in",
            trigger_type=TriggerType.H24_POST_VISIT,
            status=TaskStatus.SCHEDULED,
            scheduled_for=datetime.now(timezone.utc) + timedelta(days=1),
            channel="WHATSAPP",
        )
        session.add(task)
        session.commit()
        yield session, patient.id, task.id, engine
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_required_routine_reply_extracts_adherence_and_persists(db):
    session, patient_id, task_id, _ = db
    text = "Feeling much better today, took my morning tablets after breakfast."
    state = run_inbound(session, patient_id, text, task_id)

    triage = state["triage"]
    inbound = session.scalar(select(Message).where(Message.direction == "inbound"))
    assert state["decision"] == "ROUTINE_ACKNOWLEDGED"
    assert triage.intent == TriageIntent.GENERAL_OK
    assert triage.medication_adherence is True
    assert inbound.sender == MessageSender.PATIENT
    assert inbound.content == text
    assert inbound.timestamp == inbound.created_at
    assert inbound.structured_extraction == triage.model_dump(mode="json")
    assert session.get(FollowUpTask, task_id).status == TaskStatus.RESOLVED
    metrics = dashboard_metrics(session)
    assert metrics.containment_rate == 1
    assert metrics.completed_count == 1
    assert metrics.medication_adherence_rate == 1
    assert set(inbound.structured_extraction) == {
        "intent",
        "reported_symptoms",
        "pain_or_severity_score",
        "medication_adherence",
        "red_flag_detected",
        "confidence_score",
    }


def test_context_loader_reads_recent_messages_without_mutating_history(db):
    session, patient_id, task_id, _ = db
    prior = append_message(
        session,
        patient_id,
        task_id,
        "inbound",
        "WHATSAPP",
        "Earlier fictional conversation.",
        actor="patient",
    )
    session.flush()
    before_ids = list(session.scalars(select(Message.id).where(Message.patient_id == patient_id)))
    state = context_loader_node(
        {"db": session, "mode": "inbound", "patient_id": patient_id, "task_id": task_id}
    )
    assert [message.id for message in state["prior_messages"]] == [prior.id]
    assert state["prior_messages"][0].body == "Earlier fictional conversation."
    assert session.get(Message, prior.id).body == "Earlier fictional conversation."
    assert list(session.scalars(select(Message.id).where(Message.patient_id == patient_id))) == before_ids


def test_required_reschedule_request_proposes_requested_friday_morning(db):
    session, patient_id, task_id, _ = db
    text = "I have work tomorrow, can we move my follow-up to Friday morning?"
    state = run_inbound(session, patient_id, text, task_id)

    proposal = session.scalar(select(Appointment).where(Appointment.proposal_only.is_(True)))
    assert state["decision"] == "RESCHEDULE_PROPOSED"
    assert state["triage"].intent == TriageIntent.RESCHEDULE_REQUEST
    assert proposal.visit_date.weekday() == 4
    assert proposal.visit_date.hour < 12
    assert "Proposal — not booked" in state["response"]
    assert "must confirm" in state["response"]


def test_requested_time_collision_uses_another_available_slot(db):
    session, patient_id, task_id, _ = db
    text = "Can we move my follow-up to Friday morning?"
    requested, _ = _requested_slot(text, datetime.now(timezone.utc))
    session.add(
        Appointment(
            patient_id=patient_id,
            doctor_name="Dr. Other",
            department="Primary care",
            visit_date=requested,
            visit_summary="",
            prescribed_meds=[],
            followup_due_date=requested,
            status=AppointmentStatus.FOLLOWUP_PENDING,
        )
    )
    session.flush()

    run_inbound(session, patient_id, text, task_id)

    proposal = session.scalar(select(Appointment).where(Appointment.proposal_only.is_(True)))
    assert proposal.visit_date != requested
    assert proposal.visit_date.date() == requested.date()
    assert proposal.visit_date.weekday() == 4


def test_required_red_flag_reply_is_urgent_and_locks_automation(db):
    session, patient_id, task_id, _ = db
    text = "My surgical site is swelling up and I have a 103 fever with chills."
    state = run_inbound(session, patient_id, text, task_id)

    patient = session.get(Patient, patient_id)
    escalation = session.scalar(select(Escalation).where(Escalation.patient_id == patient_id))
    inbound = session.scalar(select(Message).where(Message.direction == "inbound"))
    assert state["decision"] == "URGENT_ESCALATION"
    assert state["triage"].red_flag_detected is True
    assert state["triage"].intent == TriageIntent.SYMPTOM_REPORT
    assert patient.reply_locked is True
    assert escalation.severity == EscalationSeverity.URGENT_RED_FLAG
    assert escalation.ai_sbar_summary == escalation.sbar
    assert inbound.structured_extraction["red_flag_detected"] is True
    assert "seek immediate medical care now" in state["response"]

    resolved = resolve_escalation(
        escalation.id,
        ResolveEscalationIn(resolved_by="Fictional Staff", resolution_notes="Reviewed demo escalation."),
        session,
    )
    assert resolved.status == "RESOLVED"
    assert session.get(Patient, patient_id).reply_locked is False
    assert session.scalar(
        select(AuditLog).where(
            AuditLog.action == "escalation_resolved",
            AuditLog.actor == "Fictional Staff",
        )
    ) is not None


@pytest.mark.parametrize(
    "text",
    [
        "I feel dizzy.",
        "I am fainting.",
        "I have severe bleeding.",
        "I have a 103°F fever.",
    ],
)
def test_additional_red_flag_signals(text):
    result = triage_patient_reply(text)
    assert result.red_flag_detected is True
    assert result.intent == TriageIntent.SYMPTOM_REPORT


def test_triage_schema_is_exact_and_bounds_values():
    valid = {
        "intent": "GENERAL_OK",
        "reported_symptoms": [],
        "pain_or_severity_score": 0,
        "medication_adherence": None,
        "red_flag_detected": False,
        "confidence_score": 1.0,
    }
    assert TriageResult.model_validate(valid).intent == TriageIntent.GENERAL_OK
    with pytest.raises(ValueError):
        TriageResult.model_validate({**valid, "pain_or_severity_score": 11})
    with pytest.raises(ValueError):
        TriageResult.model_validate({**valid, "pain_or_severity_score": "7"})
    with pytest.raises(ValueError):
        TriageResult.model_validate({**valid, "internal_category": "ROUTINE"})


def test_outbound_checkin_has_disclaimer_and_does_not_quote_visit_summary(db):
    session, patient_id, task_id, _ = db
    task = session.get(FollowUpTask, task_id)
    task.status = TaskStatus.SCHEDULED

    state = run_outreach(session, task_id)

    assert "not medical advice" in state["outbound_message"]
    assert "Internal note which must not be sent as advice" not in state["outbound_message"]
    assert task.attempt_count == 1
    assert task.status == TaskStatus.AWAITING_REPLY


def test_hindi_outreach_preserves_clinical_disclaimer():
    message = generate_outreach("", "Aarav", "Hindi")

    assert message.startswith("नमस्ते Aarav")
    assert "चिकित्सा सलाह नहीं" in message
    assert "दवा में बदलाव न करें" in message


def test_schema_names_patient_fields_and_append_only_audit(db):
    session, patient_id, _, engine = db
    patient = PatientOut.model_validate(session.get(Patient, patient_id))
    assert patient.full_name == "Fictional Patient"
    assert patient.age >= 0
    assert patient.gender == "Not specified"
    assert patient.preferred_language == "English"

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"conversation_messages", "clinical_escalations", "appointments", "followup_tasks"} <= tables
    assert {
        "full_name",
        "age",
        "gender",
        "phone",
        "preferred_language",
        "condition_category",
        "risk_tier",
        "created_at",
    } <= {column["name"] for column in inspector.get_columns("patients")}
    assert {
        "actor",
        "metadata_json",
        "timestamp",
    } <= {column["name"] for column in inspector.get_columns("audit_logs")}
    assert {
        "appointment_id",
        "trigger_type",
        "scheduled_for",
        "attempt_count",
        "max_attempts",
    } <= {column["name"] for column in inspector.get_columns("followup_tasks")}
    assert {
        "doctor_name",
        "department",
        "visit_date",
        "visit_summary",
        "prescribed_meds",
        "followup_due_date",
        "status",
    } <= {column["name"] for column in inspector.get_columns("appointments")}
    assert "structured_extraction" in {
        column["name"] for column in inspector.get_columns("conversation_messages")
    }
    assert {
        "sender",
        "content",
        "timestamp",
        "followup_task_id",
    } <= {column["name"] for column in inspector.get_columns("conversation_messages")}
    assert {
        "followup_task_id",
        "ai_sbar_summary",
    } <= {column["name"] for column in inspector.get_columns("clinical_escalations")}

    audit(session, "schema_check", "patient", patient_id, {"patient_id": patient_id}, actor="agent")
    session.commit()
    log = session.scalar(select(AuditLog).where(AuditLog.action == "schema_check"))
    assert log.actor == "agent"
    assert isinstance(log.metadata_json, dict)
    log.metadata_json["tampered"] = True
    with pytest.raises(ValueError, match="append-only"):
        session.commit()
    session.rollback()

    with pytest.raises(ValueError, match="append-only"):
        session.execute(delete(AuditLog).where(AuditLog.id == log.id))
    with pytest.raises(ValueError, match="append-only"):
        session.execute(update(AuditLog).where(AuditLog.id == log.id).values(actor="changed"))


def test_seed_uses_fictional_representative_records_and_supported_enums(monkeypatch):
    from app import seed

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(seed, "SessionLocal", lambda: Session(engine, expire_on_commit=False))
    monkeypatch.setattr(seed, "create_database", lambda: Base.metadata.create_all(engine))

    seed.seed_demo_data()

    with Session(engine) as session:
        patients = list(session.scalars(select(Patient)))
        tasks = list(session.scalars(select(FollowUpTask)))
        appointments = list(session.scalars(select(Appointment)))
        assert len(patients) == len(tasks) == len(appointments) == 4
        assert any(patient.preferred_language == "Hindi" for patient in patients)
        assert any("Post-operative" in patient.condition_category for patient in patients)
        assert any("Chronic care" in patient.condition_category for patient in patients)
        assert {task.channel for task in tasks} == {"WHATSAPP", "SMS", "VOICE_SIM"}
        assert {task.trigger_type.value for task in tasks} == {
            "24H_POST_VISIT",
            "MEDICATION_ADHERENCE",
            "MISSED_APPOINTMENT_RECOVERY",
            "LAB_REVIEW",
        }
        assert any(appointment.status == AppointmentStatus.NO_SHOW for appointment in appointments)
    engine.dispose()


def test_message_history_cannot_be_edited(db):
    session, patient_id, task_id, _ = db
    run_inbound(session, patient_id, "Doing well today.", task_id)
    session.commit()
    message = session.scalar(select(Message).where(Message.direction == "inbound"))
    message.body = "Changed historical message"

    with pytest.raises(ValueError, match="append-only"):
        session.commit()
    session.rollback()


def test_api_returns_ui_fields_filters_tasks_and_honors_safety_lock(db, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.database import get_db

    _, patient_id, task_id, engine = db

    def override_get_db():
        with Session(engine, expire_on_commit=False) as api_session:
            yield api_session

    main.app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(main, "create_database", lambda: None)
    monkeypatch.setattr(main.settings, "scheduler_interval_seconds", 120)
    try:
        with TestClient(main.app) as client:
            assert client.get("/api/health").json() == {"status": "ok"}
            assert client.get("/api/docs").status_code == 200
            assert client.get("/api/openapi.json").status_code == 200
            patient = client.get("/api/patients").json()[0]
            assert {"full_name", "age", "gender", "preferred_language", "condition_category", "risk_tier"} <= patient.keys()
            task = client.get("/api/tasks").json()[0]
            assert task["channel"] == "WHATSAPP"
            for query in (
                f"status={task['status']}",
                f"patient_id={patient_id}",
                f"trigger_type={task['trigger_type']}",
            ):
                filtered = client.get(f"/api/tasks?{query}")
                assert filtered.status_code == 200 and filtered.json()
            timeline = client.get(f"/api/patients/{patient_id}/timeline").json()
            assert timeline["patient"]["full_name"] == patient["full_name"]
            triggered = client.post(f"/api/tasks/{task_id}/trigger")
            assert triggered.status_code == 200
            assert "not medical advice" in triggered.json()["message"]["body"]

            urgent = client.post(
                "/api/webhook/patient-reply",
                json={
                    "patient_id": patient_id,
                    "message": "My surgical site is swelling up and I have a 103 fever with chills.",
                },
            ).json()
            assert urgent["reply_locked"] is True
            before_outbound_count = len(
                [message for message in client.get(f"/api/patients/{patient_id}/timeline").json()["messages"]
                 if message["direction"] == "outbound"]
            )
            blocked = client.post(
                "/api/webhook/patient-reply",
                json={
                    "patient_id": patient_id,
                    "task_id": task_id,
                    "message": "Feeling much better today.",
                    "channel": "WHATSAPP",
                },
            ).json()
            assert blocked["decision"] == "LOCKED_PENDING_HUMAN_REVIEW"
            assert blocked["response_message"] is None
            after_messages = client.get(f"/api/patients/{patient_id}/timeline").json()["messages"]
            assert after_messages[-1]["channel"] == "WHATSAPP"
            assert len([message for message in after_messages if message["direction"] == "outbound"]) == before_outbound_count
            assert after_messages[-1]["structured_extraction"]["intent"] == "GENERAL_OK"

            escalation = client.get("/api/escalations").json()[0]
            assert escalation["task_id"] == task_id
            assert escalation["ai_sbar_summary"] and escalation["status"] == "OPEN"
            assert escalation["structured_extraction"]["red_flag_detected"] is True
            assert escalation["confidence_score"] is not None
            assert escalation["reported_symptoms"]
            audit_log = client.get("/api/audit-logs").json()[0]
            assert {"actor", "metadata_json", "timestamp"} <= audit_log.keys()
            searched_logs = client.get("/api/audit-logs?q=patient_reply_received")
            assert searched_logs.status_code == 200 and searched_logs.json()
            filtered_logs = client.get("/api/audit-logs?actor=patient&action=patient_reply_received")
            assert filtered_logs.status_code == 200 and filtered_logs.json()
            searched_logs = client.get("/api/audit-logs?q=patient_reply_received")
            assert searched_logs.status_code == 200 and searched_logs.json()
    finally:
        main.app.dependency_overrides.pop(get_db, None)
