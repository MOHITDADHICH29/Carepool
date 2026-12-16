from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    Escalation,
    EscalationSeverity,
    EscalationStatus,
    FollowUpTask,
    Message,
    MessageSender,
    Patient,
    TaskStatus,
)


def audit(
    db: Session,
    action: str,
    entity_type: str,
    entity_id: int | None,
    details: dict,
    actor: str,
) -> AuditLog:
    entry = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata_json=details,
    )
    db.add(entry)
    return entry


def append_message(
    db: Session,
    patient_id: int,
    task_id: int | None,
    direction: str,
    channel: str,
    body: str,
    message_type: str = "standard",
    structured_extraction: dict | None = None,
    actor: str | None = None,
) -> Message:
    message = Message(
        patient_id=patient_id,
        task_id=task_id,
        sender=MessageSender.PATIENT if direction == "inbound" else MessageSender.SYSTEM_AGENT,
        direction=direction,
        channel=channel,
        body=body,
        message_type=message_type,
        structured_extraction=structured_extraction,
    )
    db.add(message)
    db.flush()
    audit(
        db,
        "message_appended",
        "message",
        message.id,
        {
            "patient_id": patient_id,
            "task_id": task_id,
            "direction": direction,
            "channel": channel,
            "message_type": message_type,
        },
        actor=actor or ("patient" if direction == "inbound" else "agent"),
    )
    return message


def create_escalation(
    db: Session,
    patient: Patient,
    task: FollowUpTask | None,
    severity: EscalationSeverity,
    reason: str,
    sbar: str,
    actor: str = "agent",
) -> Escalation:
    escalation = Escalation(
        patient_id=patient.id,
        task_id=task.id if task else None,
        severity=severity.value,
        reason=reason,
        sbar=sbar,
        ai_sbar_summary=sbar,
        status="OPEN",
    )
    db.add(escalation)
    db.flush()
    if severity == EscalationSeverity.URGENT_RED_FLAG:
        patient.reply_locked = True
        audit(
            db,
            "patient_automated_replies_locked",
            "patient",
            patient.id,
            {"escalation_id": escalation.id, "reason": "urgent_safety_escalation"},
            actor="agent",
        )
    if task:
        task.status = (
            TaskStatus.AWAITING_REPLY
            if severity == EscalationSeverity.RESCHEDULE_REQUEST
            else TaskStatus.ESCALATED
        )
        task.last_decision = (
            severity.value
        )
        audit(
            db,
            "task_transitioned_for_escalation",
            "task",
            task.id,
            {"escalation_id": escalation.id, "status": task.status.value, "decision": task.last_decision},
            actor="agent",
        )
        if severity == EscalationSeverity.URGENT_RED_FLAG and task.appointment_id:
            appointment = db.get(Appointment, task.appointment_id)
            if appointment and appointment.status == AppointmentStatus.FOLLOWUP_PENDING:
                appointment.status = AppointmentStatus.ESCALATED
                audit(
                    db,
                    "appointment_escalated_for_safety_review",
                    "appointment",
                    appointment.id,
                    {"escalation_id": escalation.id, "task_id": task.id},
                    actor="agent",
                )
    audit(
        db,
        "escalation_created",
        "escalation",
        escalation.id,
        {"patient_id": patient.id, "task_id": task.id if task else None, "severity": severity.value, "reason": reason},
        actor=actor,
    )
    return escalation


def _requested_slot(request: str, now: datetime) -> tuple[datetime, bool]:
    weekdays = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    weekday_match = re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", request.lower())
    requested_time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", request.lower())
    if weekday_match:
        target_weekday = weekdays[weekday_match.group(1)]
        days_ahead = (target_weekday - now.weekday()) % 7
        if days_ahead == 0 and now.hour >= 12:
            days_ahead = 7
        day = (now + timedelta(days=days_ahead)).date()
    else:
        day = (now + timedelta(days=1)).date()
    if requested_time_match:
        hour = int(requested_time_match.group(1)) % 12
        if requested_time_match.group(3) == "pm":
            hour += 12
        minute = int(requested_time_match.group(2) or 0)
    else:
        hour, minute = 9, 0
    requested = datetime.combine(day, time(hour, minute), tzinfo=timezone.utc)
    morning = not requested_time_match or 5 <= hour < 12
    if not requested_time_match and "morning" not in request.lower():
        requested = requested.replace(hour=10)
    return requested, morning


def _slot_has_collision(db: Session, slot: datetime) -> bool:
    collision_start = slot - timedelta(minutes=29)
    collision_end = slot + timedelta(minutes=30)
    return (
        db.scalar(
            select(Appointment.id).where(
                Appointment.visit_date >= collision_start,
                Appointment.visit_date < collision_end,
                or_(
                    Appointment.status == AppointmentStatus.FOLLOWUP_PENDING,
                    Appointment.proposal_only.is_(True),
                ),
            )
        )
        is not None
    )


def propose_appointment(
    db: Session,
    patient: Patient,
    task: FollowUpTask,
    patient_request: str = "",
) -> Appointment:
    if task.appointment_id:
        existing = db.get(Appointment, task.appointment_id)
        if existing and existing.proposal_only:
            return existing
    now = datetime.now(timezone.utc)
    requested, morning = _requested_slot(patient_request, now)
    proposal = requested
    checked: set[datetime] = set()
    if morning:
        day_start = requested.replace(hour=8, minute=0, second=0, microsecond=0)
        candidates = [
            day_start.replace(hour=hour, minute=minute)
            for hour in range(8, 12)
            for minute in (0, 30)
        ]
        candidates.sort(key=lambda slot: abs((slot - requested).total_seconds()))
        candidates = [slot for slot in candidates if slot >= now]
    else:
        candidates = [requested + timedelta(minutes=30 * index) for index in range(8)]
        candidates = [slot for slot in candidates if slot >= now]
    for candidate in candidates:
        checked.add(candidate)
        if not _slot_has_collision(db, candidate):
            proposal = candidate
            break
    else:
        next_day = requested.date() + timedelta(days=1)
        for _ in range(30):
            if next_day.weekday() < 5:
                available = None
                for hour in range(8, 12):
                    for minute in (0, 30):
                        candidate = datetime.combine(
                            next_day, time(hour, minute), tzinfo=timezone.utc
                        )
                        checked.add(candidate)
                        if not _slot_has_collision(db, candidate):
                            available = candidate
                            break
                    if available:
                        break
                if available is not None:
                    proposal = available
                    break
            next_day += timedelta(days=1)
        else:
            raise RuntimeError("No available appointment proposal could be found")

    appointment = Appointment(
        patient_id=patient.id,
        doctor_name="Care Team",
        department="Follow-up",
        visit_date=proposal,
        visit_summary=patient.visit_summary,
        prescribed_meds=[patient.medication_name] if patient.medication_name else [],
        followup_due_date=proposal,
        status=AppointmentStatus.FOLLOWUP_PENDING,
        proposal_only=True,
    )
    db.add(appointment)
    db.flush()
    task.appointment_id = appointment.id
    task.last_decision = "RESCHEDULE_PROPOSED"
    task.status = TaskStatus.AWAITING_REPLY
    audit(
        db,
        "appointment_slot_proposed",
        "appointment",
        appointment.id,
        {
            "patient_id": patient.id,
            "task_id": task.id,
            "requested_slot": requested.isoformat(),
            "proposed_slot": proposal.isoformat(),
            "collision_checked_slots": [slot.isoformat() for slot in sorted(checked)],
        },
        actor="agent",
    )
    audit(
        db,
        "task_waiting_for_reschedule_confirmation",
        "task",
        task.id,
        {
            "appointment_id": appointment.id,
            "status": TaskStatus.AWAITING_REPLY.value,
            "proposal_only": True,
        },
        actor="agent",
    )
    return appointment
