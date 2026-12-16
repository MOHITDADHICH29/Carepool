export interface Patient {
  id: string | number;
  full_name: string;
  age?: number;
  gender?: string;
  phone?: string;
  preferred_language?: string;
  condition_category?: string;
  risk_tier?: string;
}

export interface DashboardMetrics {
  containment_rate: number;
  followup_completion_rate: number;
  medication_adherence_rate: number;
  no_show_recovery_count: number;
  active_red_flag_escalations: number;
  average_agent_confidence: number;
  completed_count: number;
  total_count: number;
}

export interface FollowupTask {
  id: string | number;
  status?: string;
  task_type?: string;
  type?: string;
  channel?: string;
  due_at?: string;
  scheduled_at?: string;
  created_at?: string;
  priority?: string;
  patient?: Patient;
  [key: string]: unknown;
}

export interface Escalation {
  id: string | number;
  ai_sbar_summary?: string;
  sbar?: string;
  reported_symptoms?: string[];
  pain_or_severity_score?: number;
  confidence_score?: number | null;
  status?: string;
  severity?: string;
  created_at?: string;
  patient?: Patient;
}

export interface TimelineData {
  patient: Patient;
  appointments: Array<Record<string, unknown>>;
  tasks: FollowupTask[];
  messages: Array<Record<string, unknown>>;
  escalations: Escalation[];
  audit_logs: Array<Record<string, unknown>>;
}

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api"
).replace(/\/+$/, "");

export class ApiError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new ApiError(`Could not connect to the API at ${API_BASE_URL}.`);
  }

  if (!response.ok) {
    const body = await response.text().catch(() => "");
    throw new ApiError(
      body || `The API returned ${response.status} ${response.statusText}.`,
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  const body = await response.text();
  if (!body) return undefined as T;
  try {
    return JSON.parse(body) as T;
  } catch {
    return body as T;
  }
}

export const api = {
  metrics: () => request<DashboardMetrics>("/dashboard/metrics"),
  patients: () => request<Patient[]>("/patients"),
  timeline: (id: string | number) =>
    request<TimelineData>(`/patients/${encodeURIComponent(String(id))}/timeline`),
  tasks: () => request<FollowupTask[]>("/tasks"),
  triggerTask: (id: string | number) =>
    request<unknown>(`/tasks/${encodeURIComponent(String(id))}/trigger`, {
      method: "POST",
    }),
  patientReply: (payload: {
    patient_id: string | number;
    message: string;
    task_id?: string | number;
    channel?: string;
  }) =>
    request<unknown>("/webhook/patient-reply", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  escalations: () => request<Escalation[]>("/escalations"),
  resolveEscalation: (
    id: string | number,
    payload: { resolved_by: string; resolution_notes: string },
  ) =>
    request<unknown>(`/escalations/${encodeURIComponent(String(id))}/resolve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  auditLogs: () => request<Array<Record<string, unknown>>>("/audit-logs"),
};

export function getApiBaseUrl() {
  return API_BASE_URL;
}
