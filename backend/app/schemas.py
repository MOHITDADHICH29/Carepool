from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from app.models import (
    AppointmentStatus,
    Channel,
    EscalationSeverity,
    EscalationStatus,
    MessageSender,
    TriggerType,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, use_enum_values=True)


class TaskStatus(str, Enum):
    SCHEDULED = "SCHEDULED"
    SENT = "SENT"
    AWAITING_REPLY = "AWAITING_REPLY"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class TriageIntent(str, Enum):
    SYMPTOM_REPORT = "SYMPTOM_REPORT"
    MEDICATION_QUERY = "MEDICATION_QUERY"
    CONFIRM_APPOINTMENT = "CONFIRM_APPOINTMENT"
    RESCHEDULE_REQUEST = "RESCHEDULE_REQUEST"
    GENERAL_OK = "GENERAL_OK"
    AMBIGUOUS = "AMBIGUOUS"


class TriageResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: TriageIntent
    reported_symptoms: list[StrictStr] = Field(strict=True)
    pain_or_severity_score: StrictInt = Field(ge=0, le=10)
    medication_adherence: StrictBool | None
    red_flag_detected: StrictBool
    confidence_score: StrictFloat = Field(ge=0, le=1)


class PatientOut(StrictModel):
    id: int
    full_name: str
    age: int = Field(ge=0)
    gender: str
    preferred_language: str
    condition_category: str
    risk_tier: str
    first_name: str
    last_name: str
    phone: str
    email: str
    preferred_channel: str
    care_team: str
    visit_summary: str
    medication_name: str
    medication_instructions: str
    reply_locked: bool


class AppointmentOut(StrictModel):
    id: int
    patient_id: int
    doctor_name: str
    department: str
    visit_date: datetime
    visit_summary: str
    prescribed_meds: list[str]
    followup_due_date: datetime
    status: AppointmentStatus
    proposal_only: bool
    scheduled_at: datetime
    appointment_type: str
    notes: str


class TaskOut(StrictModel):
    id: int
    patient_id: int
    appointment_id: int | None
    title: str
    trigger_type: TriggerType
    scheduled_for: datetime
    channel: Channel
    status: TaskStatus
    attempt_count: int
    max_attempts: int
    triage_confidence: float | None
    adherence_reported: bool | None
    last_decision: str
    task_type: str
    due_at: datetime


class TaskWithPatient(TaskOut):
    patient: PatientOut


class MessageOut(StrictModel):
    id: int
    patient_id: int
    task_id: int | None
    followup_task_id: int | None
    sender: MessageSender
    direction: str
    channel: str
    content: str
    body: str
    message_type: str
    structured_extraction: TriageResult | None
    timestamp: datetime
    created_at: datetime


class EscalationOut(StrictModel):
    id: int
    patient_id: int
    task_id: int | None
    followup_task_id: int | None
    severity: EscalationSeverity
    reason: str
    sbar: str
    ai_sbar_summary: str
    status: EscalationStatus
    resolved_by: str | None
    resolution_notes: str | None
    created_at: datetime
    resolved_at: datetime | None
    patient: PatientOut | None = None
    structured_extraction: TriageResult | None = None
    reported_symptoms: list[str] = Field(default_factory=list)
    pain_or_severity_score: int | None = None
    confidence_score: float | None = None


class AuditLogOut(StrictModel):
    id: int
    actor: str
    action: str
    entity_type: str
    entity_id: int | None
    metadata_json: dict[str, Any]
    metadata: dict[str, Any]
    details: dict[str, Any]
    timestamp: datetime
    created_at: datetime


class TimelineOut(StrictModel):
    patient: PatientOut
    appointments: list[AppointmentOut]
    tasks: list[TaskOut]
    messages: list[MessageOut]
    escalations: list[EscalationOut]
    audit_logs: list[AuditLogOut]


class DashboardMetrics(StrictModel):
    followup_completion_rate: float = Field(ge=0, le=1)
    containment_rate: float = Field(ge=0, le=1)
    medication_adherence_rate: float = Field(ge=0, le=1)
    no_show_recovery_count: int = Field(ge=0)
    active_red_flag_escalations: int = Field(ge=0)
    average_agent_confidence: float = Field(ge=0, le=1)
    completed_count: int = Field(ge=0)
    total_count: int = Field(ge=0)


class PatientReplyIn(BaseModel):
    patient_id: int = Field(gt=0)
    message: str = Field(min_length=1, max_length=4000)
    task_id: int | None = Field(default=None, gt=0)
    channel: Channel | None = None

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value.strip()

class ResolveEscalationIn(BaseModel):
    resolved_by: str = Field(min_length=1, max_length=120)
    resolution_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("resolved_by", "resolution_notes")
    @classmethod
    def values_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value.strip()


class TriggerOut(StrictModel):
    task: TaskOut
    message: MessageOut | None
    decision: str
    confidence: float | None = None


class WorkflowResult(BaseModel):
    decision: str
    confidence: float | None = None
    outbound_message: str | None = None
    escalation_id: int | None = None
    triage: TriageResult | None = None
