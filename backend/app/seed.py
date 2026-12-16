from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.database import SessionLocal, create_database
from app.models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    Channel,
    FollowUpTask,
    Patient,
    TaskStatus,
    TriggerType,
)


def seed_demo_data() -> None:
    create_database()
    db = SessionLocal()
    try:
        if db.scalar(select(Patient.id).limit(1)) is not None:
            return
        now = datetime.now(timezone.utc)
        demo_patients = [
            {
                "full_name": "Aarav Mehta",
                "age": 42,
                "gender": "Male",
                "preferred_language": "Hindi",
                "condition_category": "Post-operative follow-up",
                "risk_tier": "MEDIUM",
                "phone": "+91-90000-0101",
                "email": "aarav.mehta@example.test",
                "preferred_channel": Channel.WHATSAPP.value,
                "care_team": "Fictional Mumbai Surgical Care Team",
                "visit_summary": "Post-operative review completed; follow-up requested to check recovery and answer care-coordination questions.",
                "medication_name": "Paracetamol",
                "medication_instructions": "Recorded on the fictional clinician-issued discharge list; follow that document and contact the clinic with questions.",
            },
            {
                "full_name": "Mira Iyer",
                "age": 50,
                "gender": "Female",
                "preferred_language": "English",
                "condition_category": "Chronic care — blood pressure",
                "risk_tier": "MEDIUM",
                "phone": "+91-90000-0102",
                "email": "mira.iyer@example.test",
                "preferred_channel": Channel.SMS.value,
                "care_team": "Fictional Chennai Primary Care Team",
                "visit_summary": "Routine chronic-care review completed; follow-up coordination requested.",
                "medication_name": "Amlodipine",
                "medication_instructions": "Medication is listed in the fictional patient's clinician-maintained medication record; do not change it without the care team.",
            },
            {
                "full_name": "Noah Williams",
                "age": 34,
                "gender": "Non-binary",
                "preferred_language": "English",
                "condition_category": "Chronic care — diabetes",
                "risk_tier": "LOW",
                "phone": "+1-202-555-0103",
                "email": "noah.williams@example.test",
                "preferred_channel": Channel.VOICE_SIM.value,
                "care_team": "Fictional Harbor Primary Care Team",
                "visit_summary": "Diabetes follow-up visit completed; care team requested a routine check-in.",
                "medication_name": "Metformin",
                "medication_instructions": "Recorded in the fictional clinician-issued medication plan; contact the clinic or pharmacist for medication questions.",
            },
            {
                "full_name": "Leila Haddad",
                "age": 58,
                "gender": "Female",
                "preferred_language": "English",
                "condition_category": "Missed appointment recovery",
                "risk_tier": "MEDIUM",
                "phone": "+44-7700-900104",
                "email": "leila.haddad@example.test",
                "preferred_channel": Channel.SMS.value,
                "care_team": "Fictional Riverside Care Coordination",
                "visit_summary": "A scheduled follow-up was missed; the care team can help coordinate another visit.",
                "medication_name": "Atorvastatin",
                "medication_instructions": "Medication is listed in the fictional patient's clinician-maintained medication record; contact the care team with questions.",
            },
        ]
        patients = [Patient(**data) for data in demo_patients]
        db.add_all(patients)
        db.flush()
        appointments = [
            Appointment(
                patient_id=patients[0].id,
                doctor_name="Dr. Ananya Rao",
                department="Surgery",
                visit_date=now - timedelta(days=1),
                visit_summary=patients[0].visit_summary,
                prescribed_meds=[patients[0].medication_name],
                followup_due_date=now + timedelta(hours=6),
                status=AppointmentStatus.COMPLETED,
            ),
            Appointment(
                patient_id=patients[1].id,
                doctor_name="Dr. Kavita Nair",
                department="Primary care",
                visit_date=now - timedelta(days=2),
                visit_summary=patients[1].visit_summary,
                prescribed_meds=[patients[1].medication_name],
                followup_due_date=now + timedelta(hours=8),
                status=AppointmentStatus.COMPLETED,
            ),
            Appointment(
                patient_id=patients[2].id,
                doctor_name="Dr. Morgan Lee",
                department="Endocrinology",
                visit_date=now - timedelta(days=1),
                visit_summary=patients[2].visit_summary,
                prescribed_meds=[patients[2].medication_name],
                followup_due_date=now + timedelta(hours=12),
                status=AppointmentStatus.COMPLETED,
            ),
            Appointment(
                patient_id=patients[3].id,
                doctor_name="Dr. Samira Haddad",
                department="Care coordination",
                visit_date=now - timedelta(days=4),
                visit_summary=patients[3].visit_summary,
                prescribed_meds=[patients[3].medication_name],
                followup_due_date=now + timedelta(days=1),
                status=AppointmentStatus.NO_SHOW,
            ),
        ]
        db.add_all(appointments)
        db.flush()
        tasks = [
            FollowUpTask(
                patient_id=patients[0].id,
                appointment_id=appointments[0].id,
                title="Post-operative check-in",
                trigger_type=TriggerType.H24_POST_VISIT,
                status=TaskStatus.SCHEDULED,
                scheduled_for=now + timedelta(hours=6),
                channel=Channel.WHATSAPP,
            ),
            FollowUpTask(
                patient_id=patients[1].id,
                appointment_id=appointments[1].id,
                title="Medication adherence check-in",
                trigger_type=TriggerType.MEDICATION_ADHERENCE,
                status=TaskStatus.SCHEDULED,
                scheduled_for=now + timedelta(hours=8),
                channel=Channel.SMS,
            ),
            FollowUpTask(
                patient_id=patients[2].id,
                appointment_id=appointments[2].id,
                title="Chronic-care check-in",
                trigger_type=TriggerType.LAB_REVIEW,
                status=TaskStatus.SCHEDULED,
                scheduled_for=now + timedelta(hours=12),
                channel=Channel.VOICE_SIM,
            ),
            FollowUpTask(
                patient_id=patients[3].id,
                appointment_id=appointments[3].id,
                title="Missed appointment recovery",
                trigger_type=TriggerType.MISSED_APPOINTMENT_RECOVERY,
                status=TaskStatus.SCHEDULED,
                scheduled_for=now + timedelta(days=1),
                channel=Channel.SMS,
            ),
        ]
        db.add_all(tasks)
        db.flush()
        db.add(
            AuditLog(
                actor="system",
                action="fictional_demo_data_seeded",
                entity_type="cohort",
                entity_id=None,
                metadata_json={"patient_count": len(patients), "task_count": len(tasks)},
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_demo_data()
