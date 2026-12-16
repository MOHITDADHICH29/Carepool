from __future__ import annotations

import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.schemas import TriageIntent, TriageResult
from app.settings import settings


RED_FLAG_PATTERNS = (
    r"\b(chest pain|can't breathe|cannot breathe|trouble breathing|shortness of breath)\b",
    r"\b(uncontrolled bleeding|heavy bleeding|severe bleeding|faint(?:ed|ing)?|passed out|seizure|dizz(?:y|iness))\b",
    r"\b(high fever|fever.{0,20}(?:103|104|105)|(?:103|104|105).{0,20}fever)\b",
    r"\b(?:103|104|105)\s*°?\s*f\b",
    r"\b(worsening swelling|rapid swelling|red streaks|severe allergic reaction)\b",
    r"\b(?:post[- ]?operative|after (?:my )?surgery|surgical site).{0,50}\bswell(?:ing|ed|ing up)?\b",
    r"\bfever\b.{0,30}\bswell(?:ing|ed|ing up)?\b",
    r"\b(pain(?: level)?\s*(?:is|of|:)?\s*(?:[7-9]|10)\s*(?:/10)?)\b",
)

RESCHEDULE_PATTERNS = (
    r"\b(reschedule|another time|move my (?:follow[- ]?up|appointment)|"
    r"move the (?:follow[- ]?up|appointment)|change my appointment|change my follow[- ]?up)\b",
)
SYMPTOM_TERMS = (
    ("swelling", r"\bswell(?:ing|ed|ing up)?\b"),
    ("fever", r"\bfever\b"),
    ("chills", r"\bchills?\b"),
    ("pain", r"\bpain\b"),
    ("bleeding", r"\bbleeding\b"),
    ("breathing difficulty", r"\b(?:can't breathe|cannot breathe|trouble breathing|shortness of breath)\b"),
    ("dizziness", r"\bdizz(?:y|iness)\b"),
)


def _mock_triage(message: str) -> TriageResult:
    text = message.lower()
    red_flag = any(re.search(pattern, text) for pattern in RED_FLAG_PATTERNS)
    pain_match = re.search(
        r"\b(?:(?:pain|severity)(?: level| score)?\s*(?:is|of|:)?\s*)"
        r"(10|[0-9])(?:\s*(?:/|out of)\s*10)?\b",
        text,
    )
    severity = int(pain_match.group(1)) if pain_match else 0
    red_flag = red_flag or severity >= 7
    reported_symptoms = [label for label, pattern in SYMPTOM_TERMS if re.search(pattern, text)]
    if "surgical site" in text and "swelling" in text:
        reported_symptoms = ["surgical site swelling"] + [
            item for item in reported_symptoms if item != "swelling"
        ]
    fever_match = re.search(r"\b(10[0-9]|11[0-9])\s*(?:°\s*)?(?:f|degrees?)?\s*fever\b|\bfever\s*(?:of\s*)?(10[0-9]|11[0-9])", text)
    if fever_match:
        temperature = fever_match.group(1) or fever_match.group(2)
        reported_symptoms.append(f"fever {temperature}°F")

    medication_adherence = None
    if re.search(r"\b(took|taking|taken|took my|took the)\b.{0,50}\b(tablets?|meds?|medication)\b", text):
        medication_adherence = True
    elif re.search(
        r"\b(missed|forgot|stopped|not taking|haven't taken|have not taken)\b.{0,60}\b(tablets?|meds?|medication)\b",
        text,
    ):
        medication_adherence = False

    reschedule = any(re.search(pattern, text) for pattern in RESCHEDULE_PATTERNS)
    medication_query = any(
        phrase in text
        for phrase in ("side effect", "dosage", "dose", "should i take", "can i take", "medication question")
    )
    appointment_confirmed = any(
        phrase in text
        for phrase in ("confirm my appointment", "confirm the appointment", "i'll be there", "i will be there")
    )
    positive_update = any(
        phrase in text
        for phrase in ("feeling much better", "feeling better", "doing well", "improving", "no problems", "feeling fine")
    )

    if red_flag:
        intent, confidence = TriageIntent.SYMPTOM_REPORT, 0.99
    elif reschedule:
        intent, confidence = TriageIntent.RESCHEDULE_REQUEST, 0.97
    elif medication_query:
        intent, confidence = TriageIntent.MEDICATION_QUERY, 0.94
    elif reported_symptoms:
        intent, confidence = TriageIntent.SYMPTOM_REPORT, 0.90
    elif appointment_confirmed:
        intent, confidence = TriageIntent.CONFIRM_APPOINTMENT, 0.94
    elif positive_update:
        intent, confidence = TriageIntent.GENERAL_OK, 0.97
    elif any(term in text for term in ("unclear", "not sure", "maybe", "something", "help")) or len(text.split()) < 2:
        intent, confidence = TriageIntent.AMBIGUOUS, 0.58
    else:
        intent, confidence = TriageIntent.AMBIGUOUS, 0.62

    return TriageResult(
        intent=intent,
        reported_symptoms=reported_symptoms,
        pain_or_severity_score=severity,
        medication_adherence=medication_adherence,
        red_flag_detected=red_flag,
        confidence_score=confidence,
    )


def _provider_triage(message: str, visit_summary: str) -> TriageResult:
    prompt = (
        "Classify this patient follow-up reply for clinic workflow routing. Do not diagnose or recommend "
        "treatment. Flag emergency warning signs and pain/severity >= 7/10 for urgent human escalation. "
        "Clinical questions, ambiguity, and rescheduling must be routed, not answered. Return only JSON "
        "with exactly these fields: intent (SYMPTOM_REPORT, MEDICATION_QUERY, CONFIRM_APPOINTMENT, "
        "RESCHEDULE_REQUEST, GENERAL_OK, AMBIGUOUS), reported_symptoms (array of strings), "
        "pain_or_severity_score (integer 0 through 10), medication_adherence (boolean or null), "
        "red_flag_detected (boolean), confidence_score (number 0 through 1).\n"
        f"Documented care context (do not repeat as advice): {visit_summary[:1200]}\n"
        f"Patient message: {message[:4000]}"
    )
    if settings.ai_provider.lower() == "gemini":
        key = settings.gemini_api_key
        if not key:
            raise RuntimeError("GEMINI_API_KEY is required when mock mode is disabled")
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.ai_model}:generateContent"
        )
        body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}}
        request = Request(
            url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read())
        raw = payload["candidates"][0]["content"]["parts"][0]["text"]
    else:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required when mock mode is disabled")
        body = {
            "model": settings.ai_model,
            "messages": [
                {"role": "system", "content": "Return JSON only with exactly the requested fields."},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        request = Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {settings.openai_api_key}",
            },
        )
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read())
        raw = payload["choices"][0]["message"]["content"]
    return TriageResult.model_validate_json(raw)


def triage_patient_reply(message: str, visit_summary: str = "") -> TriageResult:
    if settings.mock_llm:
        return _mock_triage(message)
    try:
        result = _provider_triage(message, visit_summary)
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError, RuntimeError):
        result = _mock_triage(message)
        if not result.red_flag_detected:
            result.confidence_score = min(result.confidence_score, 0.60)
            result.intent = TriageIntent.AMBIGUOUS
    hard_stop = _mock_triage(message)
    if hard_stop.red_flag_detected:
        result.intent = TriageIntent.SYMPTOM_REPORT
        result.red_flag_detected = True
        result.confidence_score = max(result.confidence_score, hard_stop.confidence_score)
        result.pain_or_severity_score = max(
            result.pain_or_severity_score,
            hard_stop.pain_or_severity_score,
        )
        result.reported_symptoms = sorted(set(result.reported_symptoms + hard_stop.reported_symptoms))
    return result


def generate_outreach(
    _visit_summary: str,
    first_name: str,
    preferred_language: str = "English",
) -> str:
    name = first_name.strip() or "there"
    if preferred_language.casefold() == "hindi":
        return (
            f"नमस्ते {name}, आपकी देखभाल टीम हाल की मुलाक़ात के बाद आपका हालचाल जानना चाहती है। "
            "कृपया बताएं कि आप कैसा महसूस कर रहे हैं और क्या आपको आपकी देखभाल योजना या दवाओं के बारे में कोई सवाल है। "
            "दवाओं के सवालों के लिए अपनी देखभाल टीम से संपर्क करें; इस संदेश के आधार पर दवा में बदलाव न करें। "
            "यह स्वचालित संदेश है, चिकित्सा सलाह नहीं। तत्काल चिंता होने पर तुरंत चिकित्सा सहायता लें।"
        )
    return (
        f"Hi {name}, your care team asked us to check in after your recent visit. "
        "Please reply with an update on how you are doing and whether you have questions about the visit plan or medicines. "
        "Please contact your care team with medication questions; do not make changes based on this message. "
        "This is an automated follow-up message, not medical advice. "
        "For urgent concerns, seek immediate medical care."
    )
