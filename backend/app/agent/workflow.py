from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agent.state import FollowUpState
from app.agent.tools import append_message, audit, create_escalation, propose_appointment
from app.core_ai import generate_outreach, triage_patient_reply
from app.models import EscalationSeverity, FollowUpTask, Message, Patient, TaskStatus
from app.schemas import TriageIntent, TriageResult


def context_loader_node(state: FollowUpState) -> FollowUpState:
    db = state["db"]
    task = db.get(FollowUpTask, state.get("task_id")) if state.get("task_id") else None
    patient_id = state.get("patient_id") or (task.patient_id if task else None)
    patient = db.get(Patient, patient_id) if patient_id else None
    if not patient:
        raise ValueError("Patient not found")
    if task and task.patient_id != patient.id:
        raise ValueError("Task does not belong to patient")
    message_query = select(Message).where(Message.patient_id == patient.id)
    if state.get("inbound_message_id") is not None:
        message_query = message_query.where(Message.id != state["inbound_message_id"])
    prior_messages = list(
        db.scalars(
            message_query.order_by(Message.created_at.desc(), Message.id.desc()).limit(20)
        )
    )
    prior_messages.reverse()
    state.update(
        patient=patient,
        task=task,
        patient_id=patient.id,
        prior_messages=prior_messages,
    )
    audit(
        db,
        "workflow_context_loaded",
        "patient",
        patient.id,
        {
            "mode": state.get("mode"),
            "task_id": task.id if task else None,
            "prior_message_count": len(prior_messages),
        },
        actor="agent",
    )
    return state


def _route_after_context(state: FollowUpState) -> Literal["inbound_triage_node", "outreach_generator_node"]:
    return "inbound_triage_node" if state.get("mode") == "inbound" else "outreach_generator_node"


def outreach_generator_node(state: FollowUpState) -> FollowUpState:
    patient, task, db = state["patient"], state["task"], state["db"]
    if task.attempt_count >= task.max_attempts:
        task.status = TaskStatus.ESCALATED
        task.last_decision = "MAX_ATTEMPTS_REACHED"
        audit(
            db,
            "outreach_blocked_max_attempts",
            "task",
            task.id,
            {"attempt_count": task.attempt_count, "max_attempts": task.max_attempts},
            actor=state.get("actor", "system"),
        )
        state.update(decision="MAX_ATTEMPTS_REACHED")
        return state
    message = generate_outreach(
        patient.visit_summary,
        patient.first_name,
        patient.preferred_language,
    )
    task.attempt_count += 1
    task.status = TaskStatus.SENT
    audit(
        db,
        "task_outreach_sent",
        "task",
        task.id,
        {"attempt_count": task.attempt_count},
        actor=state.get("actor", "system"),
    )
    db.flush()
    task.last_decision = "OUTREACH_SENT"
    outbound = append_message(
        db,
        patient.id,
        task.id,
        "outbound",
        state.get("channel") or task.channel,
        message,
        "follow_up",
        actor="agent",
    )
    task.status = TaskStatus.AWAITING_REPLY
    audit(
        db,
        "task_awaiting_reply",
        "task",
        task.id,
        {"message_id": outbound.id},
        actor=state.get("actor", "system"),
    )
    audit(
        db,
        "outbound_followup_triggered",
        "task",
        task.id,
        {"message_id": outbound.id, "attempt_count": task.attempt_count},
        actor=state.get("actor", "system"),
    )
    state.update(outbound_message=message, decision="OUTREACH_SENT")
    return state


def inbound_triage_node(state: FollowUpState) -> FollowUpState:
    patient, task, db = state["patient"], state.get("task"), state["db"]
    result = (
        TriageResult.model_validate(state["triage_result"])
        if state.get("triage_result") is not None
        else triage_patient_reply(state["inbound_text"], patient.visit_summary)
    )
    if not state.get("inbound_recorded"):
        append_message(
            db,
            patient.id,
            task.id if task else None,
            "inbound",
            state.get("channel") or patient.preferred_channel,
            state["inbound_text"],
            "patient_reply",
            structured_extraction=result.model_dump(mode="json"),
            actor="patient",
        )
    if task:
        task.triage_confidence = result.confidence_score
        task.adherence_reported = result.medication_adherence
        task.last_decision = result.intent.value
    state["triage"] = result
    audit(
        db,
        "inbound_triage_completed",
        "task" if task else "patient",
        task.id if task else patient.id,
        {
            "intent": result.intent.value,
            "confidence_score": result.confidence_score,
            "red_flag_detected": result.red_flag_detected,
        },
        actor="agent",
    )
    return state


def safety_and_routing_guardrail(state: FollowUpState) -> FollowUpState:
    triage = state["triage"]
    if triage.red_flag_detected or triage.pain_or_severity_score >= 7:
        route = "escalation_node"
    elif triage.confidence_score < 0.75 or triage.intent == TriageIntent.AMBIGUOUS:
        route = "escalation_node"
    elif triage.intent == TriageIntent.RESCHEDULE_REQUEST:
        route = "scheduling_tool_node"
    elif triage.intent in (TriageIntent.SYMPTOM_REPORT, TriageIntent.MEDICATION_QUERY):
        route = "escalation_node"
    else:
        route = "empathetic_response_node"
    state["route"] = route
    task = state.get("task")
    audit(
        state["db"],
        "safety_routing_decision",
        "task" if task else "patient",
        task.id if task else state["patient"].id,
        {
            "route": route,
            "confidence_score": triage.confidence_score,
            "intent": triage.intent.value,
            "severity_score": triage.pain_or_severity_score,
            "red_flag_detected": triage.red_flag_detected,
        },
        actor="agent",
    )
    return state


def _route_after_guardrail(state: FollowUpState) -> str:
    return state["route"]


def escalation_node(state: FollowUpState) -> FollowUpState:
    patient, task, triage, db = state["patient"], state.get("task"), state["triage"], state["db"]
    urgent = triage.red_flag_detected or triage.pain_or_severity_score >= 7
    severity = (
        EscalationSeverity.URGENT_RED_FLAG
        if urgent
        else EscalationSeverity.LOW_CONFIDENCE_HANDOFF
    )
    reason = (
        "Potential red-flag symptoms or reported severity of 7/10 or higher."
        if urgent
        else "Clinical question, symptom report, low-confidence, or ambiguous reply requires staff review."
    )
    sbar = (
        f"Situation: Patient follow-up reply requires {'urgent' if urgent else 'human'} review.\n"
        f"Background: Visit context: {patient.visit_summary or 'Not provided.'}\n"
        f"Assessment: Reported symptoms: {', '.join(triage.reported_symptoms) or 'None stated.'}; "
        f"reported severity score: {triage.pain_or_severity_score}/10.\n"
        f"Recommendation: {'Contact patient promptly and follow clinic emergency protocol.' if urgent else 'Review reply and follow up with patient.'}"
    )
    escalation = create_escalation(db, patient, task, severity, reason, sbar, actor="agent")
    if urgent:
        response = (
            "Your message may need immediate attention. Please seek immediate medical care now. "
            "If this may be an emergency, call your local emergency number. We have alerted your care team."
        )
        kind = "emergency_safety_instruction"
    elif triage.intent == TriageIntent.MEDICATION_QUERY:
        response = "Thanks for letting us know. I can't answer medication questions, but I have sent your message to your care team for review."
        kind = "clinical_handoff"
    else:
        response = "Thanks for your message. I've shared it with your care team so a staff member can follow up."
        kind = "human_review_handoff"
    append_message(
        db,
        patient.id,
        task.id if task else None,
        "outbound",
        state.get("channel") or patient.preferred_channel,
        response,
        kind,
        actor="agent",
    )
    state.update(
        decision="URGENT_ESCALATION" if urgent else "HUMAN_REVIEW",
        response=response,
        escalation_id=escalation.id,
    )
    return state


def scheduling_tool_node(state: FollowUpState) -> FollowUpState:
    patient, task, db = state["patient"], state["task"], state["db"]
    appointment = propose_appointment(db, patient, task, state.get("inbound_text", ""))
    response = (
        f"Proposal — not booked: {appointment.visit_date.strftime('%A, %B %d at %I:%M %p')}. "
        "Your care team must confirm this time before it is booked."
    )
    append_message(
        db,
        patient.id,
        task.id,
        "outbound",
        state.get("channel") or patient.preferred_channel,
        response,
        "scheduling_proposal",
        actor="agent",
    )
    audit(
        db,
        "rescheduling_proposal_sent",
        "task",
        task.id,
        {"appointment_id": appointment.id},
        actor="agent",
    )
    state.update(decision="RESCHEDULE_PROPOSED", response=response)
    return state


def empathetic_response_node(state: FollowUpState) -> FollowUpState:
    patient, task, triage, db = state["patient"], state.get("task"), state["triage"], state["db"]
    response = (
        f"Thank you for the update, {patient.first_name}. Your care team has received your reply "
        "and is glad to hear from you."
    )
    append_message(
        db,
        patient.id,
        task.id if task else None,
        "outbound",
        state.get("channel") or patient.preferred_channel,
        response,
        "routine_acknowledgement",
        actor="agent",
    )
    if task:
        task.status = TaskStatus.RESOLVED
        task.last_decision = "ROUTINE_ACKNOWLEDGED"
    audit(
        db,
        "routine_followup_completed",
        "task" if task else "patient",
        task.id if task else patient.id,
        {"confidence_score": triage.confidence_score},
        actor="agent",
    )
    state.update(decision="ROUTINE_ACKNOWLEDGED", response=response)
    return state


def _build_graph():
    graph = StateGraph(FollowUpState)
    graph.add_node("context_loader_node", context_loader_node)
    graph.add_node("outreach_generator_node", outreach_generator_node)
    graph.add_node("inbound_triage_node", inbound_triage_node)
    graph.add_node("safety_and_routing_guardrail", safety_and_routing_guardrail)
    graph.add_node("escalation_node", escalation_node)
    graph.add_node("scheduling_tool_node", scheduling_tool_node)
    graph.add_node("empathetic_response_node", empathetic_response_node)
    graph.add_edge(START, "context_loader_node")
    graph.add_conditional_edges(
        "context_loader_node",
        _route_after_context,
        {"inbound_triage_node": "inbound_triage_node", "outreach_generator_node": "outreach_generator_node"},
    )
    graph.add_edge("outreach_generator_node", END)
    graph.add_edge("inbound_triage_node", "safety_and_routing_guardrail")
    graph.add_conditional_edges(
        "safety_and_routing_guardrail",
        _route_after_guardrail,
        {
            "escalation_node": "escalation_node",
            "scheduling_tool_node": "scheduling_tool_node",
            "empathetic_response_node": "empathetic_response_node",
        },
    )
    for node in ("escalation_node", "scheduling_tool_node", "empathetic_response_node"):
        graph.add_edge(node, END)
    return graph.compile()


workflow = _build_graph()


def run_outreach(
    db,
    task_id: int,
    channel: str | None = None,
    actor: str = "system",
) -> FollowUpState:
    return workflow.invoke(
        {"db": db, "task_id": task_id, "mode": "outbound", "channel": channel or "", "actor": actor}
    )


def run_inbound(
    db,
    patient_id: int,
    message: str,
    task_id: int | None = None,
    channel: str = "SMS",
    triage_result: TriageResult | dict | None = None,
    inbound_recorded: bool = False,
    inbound_message_id: int | None = None,
) -> FollowUpState:
    return workflow.invoke(
        {
            "db": db,
            "patient_id": patient_id,
            "task_id": task_id,
            "mode": "inbound",
            "inbound_text": message,
            "channel": channel,
            "triage_result": triage_result,
            "inbound_recorded": inbound_recorded,
            "inbound_message_id": inbound_message_id,
        }
    )
