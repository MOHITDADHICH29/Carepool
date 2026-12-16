from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.agent.tools import append_message, audit
from app.agent.workflow import run_inbound, run_outreach
from app.core_ai import triage_patient_reply
from app.database import SessionLocal, create_database, get_db
from app.models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    Escalation,
    EscalationSeverity,
    EscalationStatus,
    FollowUpTask,
    Message,
    Patient,
    TaskStatus,
    TriggerType,
)
from app.schemas import (
    AuditLogOut,
    DashboardMetrics,
    EscalationOut,
    PatientOut,
    PatientReplyIn,
    ResolveEscalationIn,
    TaskOut,
    TaskWithPatient,
    TimelineOut,
    TriageResult,
    TriggerOut,
)
from app.settings import VERCEL_DEMO_DATABASE_URL, is_vercel_runtime, settings

logger = logging.getLogger("clinic_followup")
scheduler = BackgroundScheduler(timezone="UTC")


def _serialize_audit(entry: AuditLog) -> AuditLogOut:
    metadata = entry.metadata_json if isinstance(entry.metadata_json, dict) else {}
    return AuditLogOut(
        id=entry.id,
        actor=entry.actor,
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        metadata=metadata,
        details=metadata,
        created_at=entry.timestamp,
        timestamp=entry.timestamp,
        metadata_json=metadata,
    )


def _serialize_escalation(row: Escalation, db: Session) -> EscalationOut:
    message_query = select(Message).where(
        Message.patient_id == row.patient_id,
        Message.direction == "inbound",
        Message.created_at <= row.created_at,
    )
    if row.task_id is not None:
        message_query = message_query.where(Message.task_id == row.task_id)
    message = db.scalar(message_query.order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
    extraction = (
        TriageResult.model_validate(message.structured_extraction)
        if message is not None and message.structured_extraction
        else None
    )
    serialized = {
        **{column.name: getattr(row, column.name) for column in Escalation.__table__.columns},
        "task_id": row.task_id,
        "patient": PatientOut.model_validate(row.patient) if row.patient else None,
        "structured_extraction": extraction,
        "reported_symptoms": extraction.reported_symptoms if extraction else [],
        "pain_or_severity_score": extraction.pain_or_severity_score if extraction else None,
        "confidence_score": extraction.confidence_score if extraction else None,
    }
    return EscalationOut.model_validate(serialized)


def run_due_tasks() -> int:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        due_ids = list(
            db.scalars(
                select(FollowUpTask.id)
                .where(
                    FollowUpTask.status == TaskStatus.SCHEDULED.value,
                    FollowUpTask.scheduled_for <= now,
                )
                .order_by(FollowUpTask.scheduled_for, FollowUpTask.id)
            )
        )
    triggered = 0
    for task_id in due_ids:
        db = SessionLocal()
        try:
            task = db.get(FollowUpTask, task_id)
            if not task or task.status != TaskStatus.SCHEDULED.value:
                continue
            due_at = task.scheduled_for.replace(tzinfo=timezone.utc) if task.scheduled_for.tzinfo is None else task.scheduled_for
            if due_at > now:
                continue
            patient = db.get(Patient, task.patient_id)
            if not patient or patient.reply_locked:
                if patient:
                    task.status = TaskStatus.ESCALATED
                    task.last_decision = "BLOCKED_BY_SAFETY_LOCK"
                    audit(
                        db,
                        "scheduled_outreach_skipped_locked",
                        "task",
                        task.id,
                        {"patient_id": patient.id},
                        actor="scheduler",
                    )
                    db.commit()
                continue
            run_outreach(db, task.id, actor="scheduler")
            db.commit()
            triggered += 1
        except Exception:
            db.rollback()
            logger.exception("Due follow-up task %s failed", task_id)
        finally:
            db.close()
    return triggered


def _initialize_database() -> None:
    if is_vercel_runtime() and settings.database_url == VERCEL_DEMO_DATABASE_URL:
        from app.seed import seed_demo_data

        seed_demo_data()
    else:
        create_database()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _initialize_database()
    if not is_vercel_runtime() and not scheduler.running:
        scheduler.add_job(
            run_due_tasks,
            trigger=IntervalTrigger(seconds=max(5, settings.scheduler_interval_seconds)),
            id="due-follow-up-tasks",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )
        scheduler.start()
    try:
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)


app = FastAPI(
    title="Clinic Patient Follow-Up & Triage API",
    version="1.0.0",
    description="Fictional workflow-support demo; not a medical device or substitute for clinical judgment.",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/dashboard/metrics", response_model=DashboardMetrics)
def dashboard_metrics(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(FollowUpTask.id))) or 0
    completed = db.scalar(
        select(func.count(FollowUpTask.id)).where(FollowUpTask.status == TaskStatus.RESOLVED.value)
    ) or 0
    resolved_without_escalation = db.scalar(
        select(func.count(FollowUpTask.id))
        .where(
            FollowUpTask.status == TaskStatus.RESOLVED.value,
            ~select(Escalation.id)
            .where(Escalation.task_id == FollowUpTask.id)
            .exists(),
        )
    ) or 0
    adherence_total = db.scalar(
        select(func.count(FollowUpTask.id)).where(FollowUpTask.adherence_reported.is_not(None))
    ) or 0
    adherence_yes = db.scalar(
        select(func.count(FollowUpTask.id)).where(FollowUpTask.adherence_reported.is_(True))
    ) or 0
    recovered = db.scalar(
        select(func.count(Appointment.id)).where(Appointment.status == AppointmentStatus.RESCHEDULED.value)
    ) or 0
    active_escalations = db.scalar(
        select(func.count(Escalation.id)).where(
            Escalation.status.in_([EscalationStatus.OPEN, EscalationStatus.ACKNOWLEDGED]),
            Escalation.severity == EscalationSeverity.URGENT_RED_FLAG,
        )
    ) or 0
    confidence = db.scalar(select(func.avg(FollowUpTask.triage_confidence))) or 0
    return DashboardMetrics(
        followup_completion_rate=completed / total if total else 0,
        containment_rate=resolved_without_escalation / total if total else 0,
        medication_adherence_rate=adherence_yes / adherence_total if adherence_total else 0,
        no_show_recovery_count=recovered,
        active_red_flag_escalations=active_escalations,
        average_agent_confidence=float(confidence),
        completed_count=completed,
        total_count=total,
    )


@app.get("/api/patients", response_model=list[PatientOut])
def list_patients(db: Session = Depends(get_db)):
    return list(db.scalars(select(Patient).order_by(Patient.full_name)))


@app.get("/api/patients/{patient_id}/timeline", response_model=TimelineOut)
def patient_timeline(patient_id: int, db: Session = Depends(get_db)):
    patient = db.get(Patient, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    appointments = list(
        db.scalars(select(Appointment).where(Appointment.patient_id == patient_id).order_by(Appointment.visit_date.desc()))
    )
    tasks = list(
        db.scalars(select(FollowUpTask).where(FollowUpTask.patient_id == patient_id).order_by(FollowUpTask.scheduled_for.desc()))
    )
    messages = list(
        db.scalars(select(Message).where(Message.patient_id == patient_id).order_by(Message.created_at, Message.id))
    )
    escalations = list(
        db.scalars(select(Escalation).where(Escalation.patient_id == patient_id).order_by(Escalation.created_at.desc()))
    )
    entity_filters = [
        (AuditLog.entity_type == "patient") & (AuditLog.entity_id == patient_id),
        cast(AuditLog.metadata_json, String).contains(f'"patient_id": {patient_id}'),
        cast(AuditLog.metadata_json, String).contains(f'"patient_id":{patient_id}'),
    ]
    for kind, rows in (
        ("task", tasks),
        ("message", messages),
        ("escalation", escalations),
        ("appointment", appointments),
    ):
        ids = [row.id for row in rows]
        if ids:
            entity_filters.append((AuditLog.entity_type == kind) & AuditLog.entity_id.in_(ids))
    logs = list(
        db.scalars(
            select(AuditLog).where(or_(*entity_filters)).order_by(AuditLog.timestamp, AuditLog.id)
        )
    )
    return TimelineOut(
        patient=patient,
        appointments=appointments,
        tasks=tasks,
        messages=messages,
        escalations=[_serialize_escalation(row, db) for row in escalations],
        audit_logs=[_serialize_audit(row) for row in logs],
    )


@app.get("/api/tasks", response_model=list[TaskWithPatient])
def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    patient_id: int | None = Query(default=None, gt=0),
    trigger_type: str | None = Query(default=None, min_length=1, max_length=40),
    db: Session = Depends(get_db),
):
    query = select(FollowUpTask).options(joinedload(FollowUpTask.patient))
    if status_filter is not None:
        if status_filter not in {value.value for value in TaskStatus}:
            raise HTTPException(status_code=422, detail="Invalid task status")
        query = query.where(FollowUpTask.status == status_filter)
    if patient_id is not None:
        query = query.where(FollowUpTask.patient_id == patient_id)
    if trigger_type is not None:
        if trigger_type not in {value.value for value in TriggerType}:
            raise HTTPException(status_code=422, detail="Invalid task trigger_type")
        query = query.where(FollowUpTask.trigger_type == trigger_type)
    tasks = db.scalars(query.order_by(FollowUpTask.scheduled_for, FollowUpTask.id))
    return [
        TaskWithPatient(
            **TaskOut.model_validate(task).model_dump(),
            patient=PatientOut.model_validate(task.patient),
        )
        for task in tasks
    ]


@app.post("/api/tasks/{task_id}/trigger", response_model=TriggerOut)
def trigger_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(FollowUpTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status != TaskStatus.SCHEDULED.value:
        raise HTTPException(status_code=409, detail="Only SCHEDULED tasks can be triggered")
    if task.attempt_count >= task.max_attempts:
        raise HTTPException(status_code=409, detail="Task has reached its maximum attempts")
    patient = db.get(Patient, task.patient_id)
    if patient.reply_locked:
        raise HTTPException(status_code=423, detail="Automated replies are locked pending human review")
    try:
        state = run_outreach(db, task.id, task.channel, actor="system")
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Failed to trigger task %s", task_id)
        raise HTTPException(status_code=500, detail="Unable to trigger follow-up")
    db.refresh(task)
    message = db.scalar(
        select(Message).where(
            Message.task_id == task_id,
            Message.direction == "outbound",
            Message.message_type == "follow_up",
        ).order_by(Message.id.desc())
    )
    return TriggerOut(
        task=task,
        message=message,
        decision=state["decision"],
        confidence=task.triage_confidence,
    )


@app.post("/api/webhook/patient-reply")
def patient_reply(payload: PatientReplyIn, db: Session = Depends(get_db)):
    patient = db.get(Patient, payload.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    task = db.get(FollowUpTask, payload.task_id) if payload.task_id else None
    if payload.task_id and not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task and task.patient_id != patient.id:
        raise HTTPException(status_code=422, detail="Task does not belong to patient")
    if task is None:
        task = db.scalar(
            select(FollowUpTask)
            .where(
                FollowUpTask.patient_id == patient.id,
                FollowUpTask.status.in_(
                    [TaskStatus.SCHEDULED, TaskStatus.SENT, TaskStatus.AWAITING_REPLY]
                ),
            )
            .order_by(FollowUpTask.scheduled_for)
        )
    channel = payload.channel.value if payload.channel else patient.preferred_channel
    try:
        triage = triage_patient_reply(payload.message, patient.visit_summary)
        inbound = append_message(
            db,
            patient.id,
            task.id if task else None,
            "inbound",
            channel,
            payload.message,
            "patient_reply",
            structured_extraction=triage.model_dump(mode="json"),
            actor="patient",
        )
        audit(
            db,
            "patient_reply_received",
            "patient",
            patient.id,
            {"message_id": inbound.id, "task_id": task.id if task else None, "channel": channel},
            actor="patient",
        )
        if patient.reply_locked:
            audit(
                db,
                "automated_reply_blocked_by_safety_lock",
                "patient",
                patient.id,
                {"message_id": inbound.id},
                actor="agent",
            )
            db.commit()
            return {
                "decision": "LOCKED_PENDING_HUMAN_REVIEW",
                "response_message": None,
                "confidence": None,
                "escalation_id": None,
                "reply_locked": True,
                "triage": triage.model_dump(mode="json"),
            }
        state = run_inbound(
            db,
            patient.id,
            payload.message,
            task.id if task else None,
            channel,
            triage_result=triage,
            inbound_recorded=True,
            inbound_message_id=inbound.id,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        db.rollback()
        logger.exception("Failed to process patient reply")
        raise HTTPException(status_code=500, detail="Unable to process patient reply")
    db.refresh(patient)
    return {
        "decision": state["decision"],
        "response_message": state.get("response"),
        "confidence": state["triage"].confidence_score,
        "escalation_id": state.get("escalation_id"),
        "reply_locked": patient.reply_locked,
        "triage": state["triage"].model_dump(mode="json"),
    }


@app.get("/api/escalations", response_model=list[EscalationOut])
def list_escalations(db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Escalation).options(joinedload(Escalation.patient)).order_by(Escalation.created_at.desc(), Escalation.id.desc())
    )
    return [_serialize_escalation(row, db) for row in rows]


@app.post("/api/escalations/{escalation_id}/resolve", response_model=EscalationOut)
def resolve_escalation(escalation_id: int, payload: ResolveEscalationIn, db: Session = Depends(get_db)):
    escalation = db.get(Escalation, escalation_id)
    if not escalation:
        raise HTTPException(status_code=404, detail="Escalation not found")
    if escalation.status not in (EscalationStatus.OPEN, EscalationStatus.ACKNOWLEDGED):
        raise HTTPException(status_code=409, detail="Escalation is already resolved")
    escalation.status = EscalationStatus.RESOLVED
    escalation.resolved_by = payload.resolved_by
    escalation.resolution_notes = payload.resolution_notes
    escalation.resolved_at = datetime.now(timezone.utc)
    patient = db.get(Patient, escalation.patient_id)
    db.flush()
    open_urgent_count = db.scalar(
        select(func.count(Escalation.id)).where(
            Escalation.patient_id == patient.id,
            Escalation.status.in_([EscalationStatus.OPEN, EscalationStatus.ACKNOWLEDGED]),
            Escalation.severity == EscalationSeverity.URGENT_RED_FLAG,
        )
    ) or 0
    patient_unlocked = escalation.severity == EscalationSeverity.URGENT_RED_FLAG and open_urgent_count == 0
    if patient_unlocked:
        patient.reply_locked = False
        audit(
            db,
            "patient_automated_replies_unlocked",
            "patient",
            patient.id,
            {"escalation_id": escalation.id, "resolved_by": payload.resolved_by},
            actor=payload.resolved_by,
        )
    if escalation.task_id:
        task = db.get(FollowUpTask, escalation.task_id)
        if task and task.status in (TaskStatus.ESCALATED, TaskStatus.AWAITING_REPLY):
            task.status = TaskStatus.RESOLVED
            task.last_decision = "HUMAN_REVIEW_RESOLVED"
            audit(
                db,
                "task_human_review_resolved",
                "task",
                task.id,
                {"escalation_id": escalation.id},
                actor=payload.resolved_by,
            )
    audit(
        db,
        "escalation_resolved",
        "escalation",
        escalation.id,
        {
            "resolved_by": payload.resolved_by,
            "resolution_notes": payload.resolution_notes,
            "patient_reply_unlocked": patient_unlocked,
            "remaining_open_urgent_escalations": open_urgent_count,
        },
        actor=payload.resolved_by,
    )
    db.commit()
    db.refresh(escalation)
    return EscalationOut.model_validate(
        {
            **{column.name: getattr(escalation, column.name) for column in Escalation.__table__.columns},
            "task_id": escalation.task_id,
            "patient": PatientOut.model_validate(patient),
        }
    )


@app.get("/api/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    q: str | None = Query(default=None, min_length=1, max_length=200),
    actor: str | None = Query(default=None, min_length=1, max_length=120),
    action: str | None = Query(default=None, min_length=1, max_length=120),
    entity_type: str | None = Query(default=None, min_length=1, max_length=80),
    entity_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    query = select(AuditLog)
    if actor is not None:
        query = query.where(AuditLog.actor == actor)
    if action is not None:
        query = query.where(AuditLog.action == action)
    if entity_type is not None:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(AuditLog.entity_id == entity_id)
    if q is not None:
        pattern = f"%{q}%"
        query = query.where(
            or_(
                AuditLog.actor.ilike(pattern),
                AuditLog.action.ilike(pattern),
                AuditLog.entity_type.ilike(pattern),
                cast(AuditLog.entity_id, String).ilike(pattern),
                cast(AuditLog.metadata_json, String).ilike(pattern),
            )
        )
    rows = db.scalars(query.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()))
    return [_serialize_audit(entry) for entry in rows]


@app.get("/api/health")
def health():
    return {"status": "ok"}
