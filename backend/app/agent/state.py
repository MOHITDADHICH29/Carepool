from __future__ import annotations

from typing import Any, TypedDict

from app.schemas import TriageResult


class FollowUpState(TypedDict, total=False):
    db: Any
    mode: str
    task_id: int
    patient_id: int
    inbound_text: str
    channel: str
    patient: Any
    task: Any
    prior_messages: list[Any]
    inbound_message_id: int
    triage: TriageResult
    triage_result: TriageResult | dict[str, Any]
    route: str
    response: str
    escalation_id: int
    decision: str
    outbound_message: str
    actor: str
    inbound_recorded: bool
