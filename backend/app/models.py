from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Enum as SAEnum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskStatus(str, Enum):
    SCHEDULED = "SCHEDULED"
    SENT = "SENT"
    AWAITING_REPLY = "AWAITING_REPLY"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class AppointmentStatus(str, Enum):
    COMPLETED = "COMPLETED"
    FOLLOWUP_PENDING = "FOLLOWUP_PENDING"
    RESCHEDULED = "RESCHEDULED"
    NO_SHOW = "NO_SHOW"
    ESCALATED = "ESCALATED"


class Channel(str, Enum):
    WHATSAPP = "WHATSAPP"
    SMS = "SMS"
    VOICE_SIM = "VOICE_SIM"


class TriggerType(str, Enum):
    H24_POST_VISIT = "24H_POST_VISIT"
    MEDICATION_ADHERENCE = "MEDICATION_ADHERENCE"
    MISSED_APPOINTMENT_RECOVERY = "MISSED_APPOINTMENT_RECOVERY"
    LAB_REVIEW = "LAB_REVIEW"


class MessageSender(str, Enum):
    SYSTEM_AGENT = "SYSTEM_AGENT"
    PATIENT = "PATIENT"
    CLINIC_STAFF = "CLINIC_STAFF"


class EscalationSeverity(str, Enum):
    URGENT_RED_FLAG = "URGENT_RED_FLAG"
    LOW_CONFIDENCE_HANDOFF = "LOW_CONFIDENCE_HANDOFF"
    RESCHEDULE_REQUEST = "RESCHEDULE_REQUEST"


class EscalationStatus(str, Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160))
    age: Mapped[int] = mapped_column(Integer)
    gender: Mapped[str] = mapped_column(String(40), default="Not specified")
    preferred_language: Mapped[str] = mapped_column(String(40), default="English")
    condition_category: Mapped[str] = mapped_column(String(100), default="General follow-up")
    risk_tier: Mapped[str] = mapped_column(String(20), default="LOW")
    phone: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    preferred_channel: Mapped[str] = mapped_column(String(20), default=Channel.SMS.value)
    care_team: Mapped[str] = mapped_column(String(120), default="Care coordination")
    visit_summary: Mapped[str] = mapped_column(Text, default="")
    medication_name: Mapped[str] = mapped_column(String(160), default="")
    medication_instructions: Mapped[str] = mapped_column(Text, default="")
    reply_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    appointments: Mapped[list[Appointment]] = relationship(back_populates="patient")
    tasks: Mapped[list[FollowUpTask]] = relationship(back_populates="patient")
    messages: Mapped[list[Message]] = relationship(back_populates="patient")
    escalations: Mapped[list[Escalation]] = relationship(back_populates="patient")

    @property
    def first_name(self) -> str:
        return self.full_name.split(maxsplit=1)[0] if self.full_name.strip() else ""

    @property
    def last_name(self) -> str:
        return self.full_name.split(maxsplit=1)[1] if len(self.full_name.split(maxsplit=1)) > 1 else ""


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    doctor_name: Mapped[str] = mapped_column(String(120), default="Care team")
    department: Mapped[str] = mapped_column(String(100), default="Primary care")
    visit_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    visit_summary: Mapped[str] = mapped_column(Text, default="")
    prescribed_meds: Mapped[list[str]] = mapped_column(JSON, default=list)
    followup_due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[AppointmentStatus] = mapped_column(
        SAEnum(
            AppointmentStatus,
            name="appointment_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        default=AppointmentStatus.FOLLOWUP_PENDING,
    )
    proposal_only: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    patient: Mapped[Patient] = relationship(back_populates="appointments")

    @property
    def scheduled_at(self) -> datetime:
        return self.visit_date

    @property
    def appointment_type(self) -> str:
        return self.department

    @property
    def notes(self) -> str:
        return self.visit_summary


class FollowUpTask(Base):
    __tablename__ = "followup_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    appointment_id: Mapped[int | None] = mapped_column(ForeignKey("appointments.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(180))
    trigger_type: Mapped[TriggerType] = mapped_column(
        SAEnum(
            TriggerType,
            name="followup_trigger_type",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        default=TriggerType.H24_POST_VISIT,
    )
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    channel: Mapped[Channel] = mapped_column(
        SAEnum(
            Channel,
            name="followup_channel",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        default=Channel.SMS,
    )
    status: Mapped[TaskStatus] = mapped_column(
        SAEnum(
            TaskStatus,
            name="followup_task_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        default=TaskStatus.SCHEDULED,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    triage_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    adherence_reported: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_decision: Mapped[str] = mapped_column(String(40), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    patient: Mapped[Patient] = relationship(back_populates="tasks")
    appointment: Mapped[Appointment | None] = relationship()

    @property
    def due_at(self) -> datetime:
        return self.scheduled_for

    @property
    def task_type(self) -> str:
        return self.trigger_type


class Message(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(
        "followup_task_id",
        ForeignKey("followup_tasks.id"),
        nullable=True,
    )
    sender: Mapped[MessageSender] = mapped_column(
        SAEnum(
            MessageSender,
            name="conversation_message_sender",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        )
    )
    direction: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column("content", Text)
    message_type: Mapped[str] = mapped_column(String(40), default="standard")
    structured_extraction: Mapped[dict[str, Any] | None] = mapped_column(
        MutableDict.as_mutable(JSON), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column("timestamp", DateTime(timezone=True), default=utcnow)

    @property
    def content(self) -> str:
        return self.body

    @property
    def timestamp(self) -> datetime:
        return self.created_at

    @property
    def followup_task_id(self) -> int | None:
        return self.task_id

    patient: Mapped[Patient] = relationship(back_populates="messages")


class Escalation(Base):
    __tablename__ = "clinical_escalations"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(
        "followup_task_id",
        ForeignKey("followup_tasks.id"),
        nullable=True,
    )
    severity: Mapped[EscalationSeverity] = mapped_column(
        SAEnum(
            EscalationSeverity,
            name="clinical_escalation_severity",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        )
    )
    reason: Mapped[str] = mapped_column(Text)
    sbar: Mapped[str] = mapped_column(Text, default="")
    ai_sbar_summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[EscalationStatus] = mapped_column(
        SAEnum(
            EscalationStatus,
            name="clinical_escalation_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        default=EscalationStatus.OPEN,
    )
    resolved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="escalations")

    @property
    def followup_task_id(self) -> int | None:
        return self.task_id


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(120), default="system")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata_json", MutableDict.as_mutable(JSON), default=dict
    )
    timestamp: Mapped[datetime] = mapped_column("timestamp", DateTime(timezone=True), default=utcnow, index=True)

    @property
    def details(self) -> dict[str, Any]:
        return self.metadata_json

    @property
    def created_at(self) -> datetime:
        return self.timestamp
