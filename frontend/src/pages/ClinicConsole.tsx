import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowDownUp,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  FileClock,
  HeartPulse,
  MessageCircle,
  MessageSquareText,
  Phone,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import StructuredExtraction from "../components/StructuredExtraction";
import {
  api,
  ApiError,
  DashboardMetrics,
  Escalation,
  FollowupTask,
  Patient,
  TimelineData,
} from "../api/client";

type View = "overview" | "simulator";

function errorText(error: unknown) {
  return error instanceof ApiError
    ? error.message
    : error instanceof Error
      ? error.message
      : "Something went wrong while loading data.";
}

function formatLabel(value: unknown) {
  if (value === undefined || value === null || value === "") return "—";
  return String(value)
    .replace(/[_-]/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function displayDate(value: unknown) {
  if (typeof value !== "string" || !value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
        hour: "numeric",
        minute: "2-digit",
      }).format(date);
}

function initials(name = "") {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}

function recordValue(record: Record<string, unknown>, ...keys: string[]) {
  for (const key of keys) {
    if (record[key] !== undefined && record[key] !== null && record[key] !== "") {
      return record[key];
    }
  }
  return undefined;
}

function Notice({
  message,
  onRetry,
  compact = false,
}: {
  message: string;
  onRetry?: () => void;
  compact?: boolean;
}) {
  return (
    <div className={`notice ${compact ? "notice-compact" : ""}`} role="alert">
      <AlertTriangle size={17} />
      <span>{message}</span>
      {onRetry && (
        <button className="notice-retry" onClick={onRetry} aria-label="Retry">
          <RefreshCw size={15} /> Retry
        </button>
      )}
    </div>
  );
}

function Loading({ label = "Loading data…" }: { label?: string }) {
  return (
    <div className="loading-state" role="status">
      <span className="loading-dot" />
      {label}
    </div>
  );
}

function Empty({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="empty-state">
      <div className="empty-icon"><FileClock size={20} /></div>
      <strong>{title}</strong>
      <span>{detail}</span>
    </div>
  );
}

function App() {
  const [view, setView] = useState<View>("overview");
  const [patientProfiles, setPatientProfiles] = useState<Patient[]>([]);
  const [patientsLoading, setPatientsLoading] = useState(true);
  const [patientsError, setPatientsError] = useState("");

  const loadPatients = useCallback(async () => {
    setPatientsLoading(true);
    setPatientsError("");
    try {
      setPatientProfiles(await api.patients());
    } catch (error) {
      setPatientsError(errorText(error));
    } finally {
      setPatientsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPatients();
  }, [loadPatients]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#" onClick={(event) => event.preventDefault()}>
          <span className="brand-mark"><HeartPulse size={20} strokeWidth={2.2} /></span>
          <span className="brand-name">careloop<span>.</span></span>
          <span className="brand-divider" />
          <span className="brand-context">Clinical operations</span>
        </a>
        <nav className="main-nav" aria-label="Main navigation">
          <button
            className={`nav-link ${view === "overview" ? "active" : ""}`}
            onClick={() => setView("overview")}
          >
            <Activity size={16} /> Overview
          </button>
          <button
            className={`nav-link ${view === "simulator" ? "active" : ""}`}
            onClick={() => setView("simulator")}
          >
            <MessageCircle size={16} /> Patient simulator
          </button>
        </nav>
        <div className="topbar-right">
          <span className="secure-label"><ShieldCheck size={15} /> Secure workspace</span>
          <span className="user-avatar" aria-label="Care team"><Users size={15} /></span>
        </div>
      </header>

      <main className="main-content">
        {view === "overview" ? (
          <Overview />
        ) : (
          <Simulator
            patients={patientProfiles}
            patientsLoading={patientsLoading}
            patientsError={patientsError}
            reloadPatients={loadPatients}
          />
        )}
      </main>
      <footer className="app-footer">
        <span>Careloop · Follow-up operations</span>
        <span>For care-team workflow support only. Not for diagnosis or treatment advice.</span>
      </footer>
    </div>
  );
}

function Overview() {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [tasks, setTasks] = useState<FollowupTask[]>([]);
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [auditLogs, setAuditLogs] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState({ metrics: true, tasks: true, escalations: true, audit: true });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState<string | number | null>(null);
  const [actionError, setActionError] = useState("");
  const [workingTask, setWorkingTask] = useState<string | number | null>(null);
  const [resolveId, setResolveId] = useState<string | number | null>(null);
  const [resolvedBy, setResolvedBy] = useState("");
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [resolveError, setResolveError] = useState("");
  const [resolving, setResolving] = useState(false);

  const loadMetrics = useCallback(async () => {
    setLoading((state) => ({ ...state, metrics: true }));
    setErrors((state) => ({ ...state, metrics: "" }));
    try { setMetrics(await api.metrics()); }
    catch (error) { setErrors((state) => ({ ...state, metrics: errorText(error) })); }
    finally { setLoading((state) => ({ ...state, metrics: false })); }
  }, []);
  const loadTasks = useCallback(async () => {
    setLoading((state) => ({ ...state, tasks: true }));
    setErrors((state) => ({ ...state, tasks: "" }));
    try { setTasks(await api.tasks()); }
    catch (error) { setErrors((state) => ({ ...state, tasks: errorText(error) })); }
    finally { setLoading((state) => ({ ...state, tasks: false })); }
  }, []);
  const loadEscalations = useCallback(async () => {
    setLoading((state) => ({ ...state, escalations: true }));
    setErrors((state) => ({ ...state, escalations: "" }));
    try { setEscalations(await api.escalations()); }
    catch (error) { setErrors((state) => ({ ...state, escalations: errorText(error) })); }
    finally { setLoading((state) => ({ ...state, escalations: false })); }
  }, []);
  const loadAudit = useCallback(async () => {
    setLoading((state) => ({ ...state, audit: true }));
    setErrors((state) => ({ ...state, audit: "" }));
    try { setAuditLogs(await api.auditLogs()); }
    catch (error) { setErrors((state) => ({ ...state, audit: errorText(error) })); }
    finally { setLoading((state) => ({ ...state, audit: false })); }
  }, []);

  const refreshAll = useCallback(() => {
    void Promise.all([loadMetrics(), loadTasks(), loadEscalations(), loadAudit()]);
  }, [loadAudit, loadEscalations, loadMetrics, loadTasks]);
  useEffect(() => { refreshAll(); }, [refreshAll]);

  const filteredTasks = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    return tasks.filter((task) => {
      const state = String(task.status || "").toLowerCase();
      const matchesStatus =
        filter === "all" ||
        (filter === "due" && /due|pending|scheduled|queued|awaiting|escalated/.test(state)) ||
        (filter === "completed" && /complete|done|resolved/.test(state));
      const patient = task.patient?.full_name || "";
      const matchesQuery =
        !normalized ||
        `${patient} ${task.task_type || task.type || ""} ${task.status || ""} ${task.channel || ""}`
          .toLowerCase()
          .includes(normalized);
      return matchesStatus && matchesQuery;
    });
  }, [filter, query, tasks]);

  const trigger = async (task: FollowupTask) => {
    setActionError("");
    setWorkingTask(task.id);
    try {
      await api.triggerTask(task.id);
      await Promise.all([loadTasks(), loadMetrics()]);
    } catch (error) {
      setActionError(errorText(error));
    } finally {
      setWorkingTask(null);
    }
  };
  const resolve = async () => {
    if (resolveId === null) return;
    setResolving(true);
    setResolveError("");
    try {
      await api.resolveEscalation(resolveId, {
        resolved_by: resolvedBy.trim(),
        resolution_notes: resolutionNotes.trim(),
      });
      setResolveId(null);
      setResolvedBy("");
      setResolutionNotes("");
      await Promise.all([loadEscalations(), loadMetrics(), loadAudit()]);
    } catch (error) {
      setResolveError(errorText(error));
    } finally {
      setResolving(false);
    }
  };

  const cards = [
    { label: "Containment rate", value: metrics ? percent(metrics.containment_rate) : "—", icon: CheckCircle2, color: "teal", detail: "Resolved without escalation", alert: false },
    { label: "Medication adherence", value: metrics ? percent(metrics.medication_adherence_rate) : "—", icon: HeartPulse, color: "blue", detail: "Reported adherence rate", alert: false },
    { label: "Open escalations", value: metrics ? number(metrics.active_red_flag_escalations) : "—", icon: AlertTriangle, color: "rose", detail: "Require care-team review", alert: Boolean(metrics?.active_red_flag_escalations) },
    { label: "Follow-ups completed", value: metrics ? number(metrics.completed_count) : "—", icon: CheckCircle2, color: "violet", detail: "Tasks resolved", alert: false },
    { label: "No-show recovery", value: metrics ? number(metrics.no_show_recovery_count) : "—", icon: Users, color: "amber", detail: "Patients re-engaged", alert: false },
  ];

  return (
    <>
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> CARE TEAM WORKSPACE</div>
          <h1>Follow-up overview</h1>
          <p>Monitor follow-up progress and review items needing care-team attention.</p>
        </div>
        <button className="button button-secondary" onClick={refreshAll}>
          <RefreshCw size={15} /> Refresh data
        </button>
      </section>

      <section className="metrics-grid" aria-label="Key metrics">
        {cards.map(({ label, value, icon: Icon, color, detail, alert }) => (
          <article className={`metric-card ${alert ? "metric-card-alert" : ""}`} key={label}>
            <div className={`metric-icon ${color}`}><Icon size={18} /></div>
            <div className="metric-label">{label}</div>
            <div className="metric-value">{loading.metrics && !metrics ? <span className="metric-skeleton" /> : value}</div>
            <div className="metric-detail">{detail}</div>
          </article>
        ))}
      </section>
      {errors.metrics && <Notice message={errors.metrics} onRetry={() => void loadMetrics()} compact />}

      <section className="section-grid">
        <div className="panel escalation-panel">
          <div className="panel-heading">
            <div>
              <div className="panel-title">Red-flag escalation queue <span className="count-pill">{escalations.filter((item) => !/resolved|closed/i.test(item.status || "")).length}</span></div>
              <div className="panel-subtitle">AI-generated SBAR summaries for care-team review</div>
            </div>
            <button className="icon-button" title="Refresh escalations" onClick={() => void loadEscalations()}><RefreshCw size={15} /></button>
          </div>
          {errors.escalations ? <Notice message={errors.escalations} onRetry={() => void loadEscalations()} compact /> : loading.escalations && !escalations.length ? <Loading label="Loading escalation queue…" /> : (
            escalations.length ? <div className="escalation-list">
              {escalations.map((item) => (
                <article className="escalation-item" key={item.id}>
                  <div className="escalation-status">
                    <span className={`severity-badge ${severityClass(item.severity)}`}>{formatLabel(item.severity || "Review")}</span>
                    <span className="status-text">{formatLabel(item.status || "Open")}</span>
                    {item.confidence_score !== undefined && item.confidence_score !== null && (
                      <span className="confidence-badge">{percent(item.confidence_score)} confidence</span>
                    )}
                  </div>
                  <div className="escalation-patient">
                    <span className="patient-avatar small">{initials(item.patient?.full_name)}</span>
                    <span>{item.patient?.full_name || "Patient record"}</span>
                    <span className="muted">{displayDate(item.created_at)}</span>
                  </div>
                  {(item.reported_symptoms?.length || (item.pain_or_severity_score ?? 0) > 0) && (
                    <div className="symptom-tags" aria-label="Extracted symptoms and severity">
                      {item.reported_symptoms?.map((symptom) => <span className="symptom-tag" key={symptom}>{symptom}</span>)}
                      {(item.pain_or_severity_score ?? 0) > 0 && (
                        <span className="symptom-tag severity-tag">Severity {item.pain_or_severity_score}/10</span>
                      )}
                    </div>
                  )}
                  <p className="sbar-text">{item.ai_sbar_summary || "No SBAR summary provided."}</p>
                  <div className="escalation-actions">
                    <button className="text-button" onClick={() => item.patient && setSelectedPatientId(item.patient.id)}>
                      Patient timeline <ArrowRight size={14} />
                    </button>
                    {item.patient?.phone && (
                      <a
                        className="button button-small button-outline"
                        href={`tel:${item.patient.phone.replace(/[^\d+]/g, "")}`}
                      >
                        Call patient
                      </a>
                    )}
                    {!/resolved|closed/i.test(item.status || "") && (
                      <button className="button button-small button-outline" onClick={() => { setResolveId(item.id); setResolvedBy(""); setResolutionNotes(""); setResolveError(""); }}>
                        Resolve
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div> : <Empty title="No escalations returned" detail="There are no escalation records to display." />
          )}
        </div>

        <div className="panel audit-panel">
          <div className="panel-heading">
            <div>
              <div className="panel-title">Recent audit activity</div>
              <div className="panel-subtitle">Recorded system and care-team events</div>
            </div>
            <span className="panel-heading-icon"><FileClock size={17} /></span>
          </div>
          {errors.audit ? <Notice message={errors.audit} onRetry={() => void loadAudit()} compact /> : loading.audit && !auditLogs.length ? <Loading label="Loading audit activity…" /> : (
            auditLogs.length ? <div className="audit-list">
              {auditLogs.slice(0, 6).map((entry, index) => (
                <div className="audit-row" key={String(recordValue(entry, "id") ?? index)}>
                  <span className="audit-dot" />
                  <div className="audit-copy">
                    <strong>{formatLabel(recordValue(entry, "action", "event_type", "event", "type") || "Activity recorded")}</strong>
                    <span>{String(recordValue(entry, "description", "details", "message") || "Audit entry")}</span>
                    <small>{displayDate(recordValue(entry, "created_at", "timestamp", "occurred_at"))}</small>
                  </div>
                </div>
              ))}
            </div> : <Empty title="No audit activity" detail="The API has not returned any audit entries." />
          )}
        </div>
      </section>

      <section className="panel pipeline-panel">
        <div className="panel-heading pipeline-heading">
          <div>
            <div className="panel-title">Follow-up pipeline</div>
            <div className="panel-subtitle">Search, review, and trigger follow-up tasks</div>
          </div>
          <span className="table-count">{tasks.length} tasks</span>
        </div>
        <div className="table-toolbar">
          <label className="search-field">
            <Search size={16} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search patient, task, channel…" />
          </label>
          <div className="filter-tabs" role="group" aria-label="Filter tasks">
            {(["all", "due", "completed"] as const).map((option) => (
              <button key={option} className={filter === option ? "selected" : ""} onClick={() => setFilter(option)}>
                {option === "due" ? "Open" : formatLabel(option)}
              </button>
            ))}
          </div>
        </div>
        {actionError && <Notice message={actionError} onRetry={() => setActionError("")} compact />}
        {errors.tasks ? <Notice message={errors.tasks} onRetry={() => void loadTasks()} compact /> : loading.tasks && !tasks.length ? <Loading label="Loading follow-up tasks…" /> : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Patient</th><th>Follow-up</th><th>Channel</th><th>Due</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {filteredTasks.map((task) => (
                  <tr key={task.id}>
                    <td>
                      <button className="patient-cell" onClick={() => task.patient && setSelectedPatientId(task.patient.id)}>
                        <span className="patient-avatar tiny">{initials(task.patient?.full_name)}</span>
                        <span>{task.patient?.full_name || "Patient record"}</span>
                      </button>
                    </td>
                    <td>{formatLabel(task.task_type || task.type || "Follow-up")}</td>
                    <td><span className="channel-label">{channelIcon(task.channel)} {formatLabel(task.channel || "—")}</span></td>
                    <td>{displayDate(task.due_at || task.scheduled_at || task.created_at)}</td>
                    <td><span className={`task-status ${statusClass(task.status)}`}><span />{formatLabel(task.status || "—")}</span></td>
                    <td className="actions-cell">
                      <button
                        className="button button-small button-primary"
                        disabled={workingTask === task.id || task.status !== "SCHEDULED"}
                        title={task.status === "SCHEDULED" ? "Trigger this follow-up" : "Only scheduled follow-ups can be triggered"}
                        onClick={() => void trigger(task)}
                      >
                        {workingTask === task.id ? <RefreshCw className="spin" size={14} /> : <MessageSquareText size={14} />}
                        Trigger
                      </button>
                    </td>
                  </tr>
                ))}
                {!filteredTasks.length && <tr><td colSpan={6}><Empty title={tasks.length ? "No matching tasks" : "No tasks returned"} detail={tasks.length ? "Try another search or filter." : "There are no follow-up tasks to display."} /></td></tr>}
              </tbody>
            </table>
          </div>
        )}
        <div className="pipeline-footer">
          <span><ArrowDownUp size={14} /> Task records are supplied by the follow-up service</span>
          <button className="text-button" onClick={() => void loadTasks()}>Reload tasks <ArrowRight size={14} /></button>
        </div>
      </section>

      {selectedPatientId !== null && (
        <PatientDrawer
          patientId={selectedPatientId}
          onClose={() => setSelectedPatientId(null)}
        />
      )}
      {resolveId !== null && (
        <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setResolveId(null); }}>
          <section className="dialog-card" role="dialog" aria-modal="true" aria-labelledby="resolve-title">
            <div className="dialog-head">
              <div><span className="dialog-kicker">CARE TEAM ACTION</span><h2 id="resolve-title">Resolve escalation</h2></div>
              <button className="icon-button" onClick={() => setResolveId(null)} aria-label="Close"><X size={18} /></button>
            </div>
            <p className="dialog-copy">Record the care-team resolution for this escalation. This action will be saved to the audit trail.</p>
            <label className="field-label" htmlFor="resolved-by">Resolved by</label>
            <input id="resolved-by" className="text-input" value={resolvedBy} onChange={(event) => setResolvedBy(event.target.value)} placeholder="Enter care-team member name" />
            <label className="field-label" htmlFor="resolution-notes">Resolution notes</label>
            <textarea id="resolution-notes" rows={4} value={resolutionNotes} onChange={(event) => setResolutionNotes(event.target.value)} placeholder="Enter the documented resolution…" />
            {resolveError && <Notice message={resolveError} compact />}
            <div className="dialog-actions">
              <button className="button button-secondary" onClick={() => setResolveId(null)}>Cancel</button>
              <button className="button button-primary" disabled={resolving || !resolvedBy.trim() || !resolutionNotes.trim()} onClick={() => void resolve()}>
                {resolving ? <RefreshCw size={15} className="spin" /> : <Check size={15} />} Confirm resolution
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}

function PatientDrawer({
  patientId,
  onClose,
}: {
  patientId: string | number;
  onClose: () => void;
}) {
  const [timeline, setTimeline] = useState<TimelineData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showExtractions, setShowExtractions] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try { setTimeline(await api.timeline(patientId)); }
    catch (caught) { setError(errorText(caught)); }
    finally { setLoading(false); }
  }, [patientId]);
  useEffect(() => { void load(); }, [load]);
  const patient = timeline?.patient;

  return (
    <div className="drawer-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <aside className="patient-drawer" role="dialog" aria-modal="true" aria-label="Patient timeline">
        <div className="drawer-head">
          <div><span className="dialog-kicker">PATIENT RECORD</span><h2>Timeline & audit</h2></div>
          <button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button>
        </div>
        {error && <Notice message={error} onRetry={() => void load()} compact />}
        {loading && !timeline ? <Loading label="Loading patient timeline…" /> : patient && (
          <>
            <div className="drawer-profile">
              <span className="patient-avatar large">{initials(patient.full_name)}</span>
              <div><h3>{patient.full_name}</h3><span>{[patient.age, patient.gender].filter(Boolean).join(" · ") || "Patient profile"}</span></div>
              <span className={`risk-badge ${severityClass(patient.risk_tier)}`}>{formatLabel(patient.risk_tier || "Risk not set")}</span>
            </div>
            <div className="profile-details">
              <span><Phone size={14} /> {patient.phone || "Phone not recorded"}</span>
              <span><MessageCircle size={14} /> {formatLabel(patient.preferred_language || "Language not set")}</span>
              <span><HeartPulse size={14} /> {formatLabel(patient.condition_category || "Condition not set")}</span>
            </div>
            <div className="drawer-section">
              <div className="drawer-section-title">Appointments <span>{timeline.appointments?.length || 0}</span></div>
              {timeline.appointments?.length ? timeline.appointments.map((entry, index) => (
                <TimelineRow key={String(recordValue(entry, "id") ?? index)} record={entry} kind="appointment" />
              )) : <p className="no-records">No appointment records returned.</p>}
            </div>
            <div className="drawer-section">
              <div className="drawer-section-title">Tasks <span>{timeline.tasks?.length || 0}</span></div>
              {timeline.tasks?.length ? timeline.tasks.map((entry, index) => (
                <TimelineRow key={String(entry.id ?? index)} record={entry as Record<string, unknown>} kind="task" />
              )) : <p className="no-records">No task records returned.</p>}
            </div>
            <div className="drawer-section">
              <div className="drawer-section-title">
                Messages <span>{timeline.messages?.length || 0}</span>
                <label className="extraction-toggle">
                  <input
                    type="checkbox"
                    checked={showExtractions}
                    onChange={(event) => setShowExtractions(event.target.checked)}
                  />
                  Show structured extraction
                </label>
              </div>
              {timeline.messages?.length ? timeline.messages.map((entry, index) => (
                <div className="message-timeline-item" key={String(recordValue(entry, "id") ?? index)}>
                  <TimelineRow record={entry} kind="message" />
                  {showExtractions && (
                    <StructuredExtraction value={entry.structured_extraction} />
                  )}
                </div>
              )) : <p className="no-records">No message records returned.</p>}
            </div>
            <div className="drawer-section">
              <div className="drawer-section-title">Escalations <span>{timeline.escalations?.length || 0}</span></div>
              {timeline.escalations?.length ? timeline.escalations.map((entry, index) => (
                <div className="timeline-entry" key={String(entry.id ?? index)}>
                  <span className={`timeline-marker ${severityClass(entry.severity)}`} />
                  <div><div className="timeline-title">{formatLabel(entry.severity || "Escalation")} · {formatLabel(entry.status || "Open")}</div>
                    <p>{entry.ai_sbar_summary || entry.sbar || "No SBAR summary provided."}</p><small>{displayDate(entry.created_at)}</small></div>
                </div>
              )) : <p className="no-records">No escalation records returned.</p>}
            </div>
            <div className="drawer-section">
              <div className="drawer-section-title">Audit log <span>{timeline.audit_logs?.length || 0}</span></div>
              {timeline.audit_logs?.length ? timeline.audit_logs.map((entry, index) => (
                <TimelineRow key={String(recordValue(entry, "id") ?? index)} record={entry} kind="audit" />
              )) : <p className="no-records">No audit entries returned for this patient.</p>}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}

function TimelineRow({ record, kind }: { record: Record<string, unknown>; kind: string }) {
  const title = recordValue(record, "title", "action", "event_type", "task_type", "type", "channel", "status");
  const body = recordValue(record, "content", "message", "description", "details", "notes", "body", "ai_sbar_summary");
  const time = recordValue(record, "created_at", "visit_date", "scheduled_at", "scheduled_for", "due_at", "timestamp", "occurred_at", "sent_at");
  return (
    <div className="timeline-entry">
      <span className="timeline-marker" />
      <div>
        <div className="timeline-title">{formatLabel(title || kind)}</div>
        {body !== undefined && <p>{String(body)}</p>}
        <small>{displayDate(time)}</small>
      </div>
    </div>
  );
}

const scenarios = [
  "Feeling much better today, took my morning tablets after breakfast.",
  "I have work tomorrow, can we move my follow-up to Friday morning?",
  "My surgical site is swelling up and I have a 103 fever with chills.",
];

function Simulator({
  patients,
  patientsLoading,
  patientsError,
  reloadPatients,
}: {
  patients: Patient[];
  patientsLoading: boolean;
  patientsError: string;
  reloadPatients: () => Promise<void>;
}) {
  const [patientId, setPatientId] = useState("");
  const [timeline, setTimeline] = useState<TimelineData | null>(null);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineError, setTimelineError] = useState("");
  const [channel, setChannel] = useState<"sms" | "whatsapp">("sms");
  const [message, setMessage] = useState("");
  const [taskId, setTaskId] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const [sent, setSent] = useState(false);

  const loadTimeline = useCallback(async (id: string) => {
    if (!id) { setTimeline(null); return; }
    setTimelineLoading(true);
    setTimelineError("");
    try { setTimeline(await api.timeline(id)); }
    catch (error) { setTimelineError(errorText(error)); setTimeline(null); }
    finally { setTimelineLoading(false); }
  }, []);

  useEffect(() => {
    if (patientId) void loadTimeline(patientId);
    else setTimeline(null);
  }, [loadTimeline, patientId]);

  const selectedPatient = patients.find((patient) => String(patient.id) === patientId);
  const messages = timeline?.messages || [];
  const orderedMessages = [...messages].sort((a, b) => {
    const aTime = new Date(String(recordValue(a, "created_at", "timestamp", "sent_at") || "")).getTime();
    const bTime = new Date(String(recordValue(b, "created_at", "timestamp", "sent_at") || "")).getTime();
    return aTime - bTime;
  });

  const sendReply = async () => {
    if (!selectedPatient || !message.trim()) return;
    setSending(true);
    setSendError("");
    setSent(false);
    try {
      await api.patientReply({
        patient_id: selectedPatient.id,
        message: message.trim(),
        ...(taskId ? { task_id: taskId } : {}),
        channel: channel.toUpperCase(),
      });
      setMessage("");
      setTaskId("");
      setSent(true);
      await loadTimeline(String(selectedPatient.id));
    } catch (error) {
      setSendError(errorText(error));
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="simulator-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> LIVE API SIMULATOR</div>
          <h1>Patient message simulator</h1>
          <p>Send a patient reply through the webhook and review the API-backed conversation timeline.</p>
        </div>
        <div className="live-pill"><span /> Live API</div>
      </div>
      {patientsError && <Notice message={patientsError} onRetry={() => void reloadPatients()} />}
      <div className="simulator-layout">
        <section className="panel simulator-controls">
          <div className="panel-heading">
            <div><div className="panel-title">Compose patient reply</div><div className="panel-subtitle">Submissions are sent to the configured backend.</div></div>
          </div>
          <label className="field-label" htmlFor="patient-select">Patient</label>
          <div className="select-wrap">
            <select id="patient-select" value={patientId} disabled={patientsLoading} onChange={(event) => { setPatientId(event.target.value); setSent(false); }}>
              <option value="">{patientsLoading ? "Loading patients…" : "Select a patient"}</option>
              {patients.map((patient) => <option key={patient.id} value={String(patient.id)}>{patient.full_name}{patient.risk_tier ? ` · ${formatLabel(patient.risk_tier)} risk` : ""}</option>)}
            </select>
            <ChevronDown size={16} />
          </div>
          {!patientsLoading && !patientsError && !patients.length && <p className="field-hint">No patient profiles were returned by the API.</p>}

          <div className="field-label channel-field-label">Channel</div>
          <div className="channel-switch" role="group" aria-label="Message channel">
            <button className={channel === "sms" ? "selected" : ""} onClick={() => setChannel("sms")}><MessageSquareText size={16} /> SMS</button>
            <button className={channel === "whatsapp" ? "selected" : ""} onClick={() => setChannel("whatsapp")}><MessageCircle size={16} /> WhatsApp</button>
          </div>
          <label className="field-label" htmlFor="task-select">Related task <span className="optional">Optional</span></label>
          <div className="select-wrap">
            <select id="task-select" value={taskId} onChange={(event) => setTaskId(event.target.value)}>
              <option value="">No task linked</option>
              {(timeline?.tasks || []).map((task) => <option key={task.id} value={String(task.id)}>{formatLabel(task.task_type || task.type || "Follow-up")} · {formatLabel(task.status || "—")}</option>)}
            </select>
            <ChevronDown size={16} />
          </div>

          <label className="field-label" htmlFor="message-input">Patient message</label>
          <textarea
            id="message-input"
            className="message-input"
            rows={5}
            value={message}
            onChange={(event) => { setMessage(event.target.value); setSent(false); }}
            placeholder="Type a patient reply…"
          />
          <div className="scenario-header"><span>Quick scenarios</span><span>Tap to insert</span></div>
          <div className="scenario-chips">
            {scenarios.map((scenario) => <button key={scenario} onClick={() => { setMessage(scenario); setSent(false); }}>{scenario}</button>)}
          </div>
          {sendError && <Notice message={sendError} compact />}
          {sent && <div className="success-message" role="status"><CheckCircle2 size={16} /> Reply accepted by the API. Conversation refreshed.</div>}
          <button className="button button-primary send-button" disabled={!selectedPatient || !message.trim() || sending} onClick={() => void sendReply()}>
            {sending ? <RefreshCw size={16} className="spin" /> : <MessageCircle size={16} />}
            {sending ? "Sending reply…" : "Send patient reply"}
          </button>
          <p className="safety-note"><ShieldCheck size={14} /> For workflow simulation only. This tool does not provide medical advice.</p>
        </section>

        <section className="panel conversation-panel">
          <div className="conversation-header">
            <div className="conversation-person">
              <span className="patient-avatar">{initials(selectedPatient?.full_name)}</span>
              <div><strong>{selectedPatient?.full_name || "Conversation preview"}</strong><span>{selectedPatient ? [selectedPatient.phone, selectedPatient.preferred_language && formatLabel(selectedPatient.preferred_language)].filter(Boolean).join(" · ") : "Select a patient to load their timeline"}</span></div>
            </div>
            {selectedPatient && <span className={`risk-badge ${severityClass(selectedPatient.risk_tier)}`}>{formatLabel(selectedPatient.risk_tier || "Risk not set")}</span>}
          </div>
          <div className="conversation-tools">
            <span><span className={`channel-indicator ${channel}`} /> {formatLabel(channel)} conversation</span>
            {selectedPatient && <button className="text-button" onClick={() => void loadTimeline(patientId)}><RefreshCw size={14} /> Refresh</button>}
          </div>
          <div className="message-thread">
            {!selectedPatient && <div className="thread-empty"><div className="empty-icon"><MessageCircle size={20} /></div><strong>Select a patient</strong><span>Choose a patient profile to load real conversation data.</span></div>}
            {selectedPatient && timelineLoading && !timeline && <Loading label="Loading patient timeline…" />}
            {timelineError && <Notice message={timelineError} onRetry={() => void loadTimeline(patientId)} compact />}
            {selectedPatient && !timelineLoading && !timelineError && !orderedMessages.length && timeline && <div className="thread-empty"><div className="empty-icon"><MessageSquareText size={20} /></div><strong>No messages returned</strong><span>There are no messages in this patient timeline yet.</span></div>}
            {orderedMessages.map((entry, index) => {
              const direction = String(recordValue(entry, "direction", "sender", "role") || "").toLowerCase();
              const isOutgoing = /out|agent|assistant|clinic|system/.test(direction);
              const text = recordValue(entry, "content", "message", "body", "text");
              const timestamp = recordValue(entry, "created_at", "timestamp", "sent_at");
              const entryChannel = recordValue(entry, "channel");
              return (
                <div className={`message-row ${isOutgoing ? "outgoing" : "incoming"}`} key={String(recordValue(entry, "id") ?? index)}>
                  <div className="message-bubble">
                    <p>{String(text ?? "Message content not supplied.")}</p>
                    <div className="message-meta"><span>{displayDate(timestamp)}</span>{entryChannel && <span>· {formatLabel(entryChannel)}</span>}</div>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="conversation-disclaimer"><ShieldCheck size={14} /> Escalation and response content is displayed as returned by the API.</div>
        </section>
      </div>
    </section>
  );
}

function percent(value: number) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const normalized = value <= 1 ? value * 100 : value;
  return `${normalized.toFixed(normalized % 1 ? 1 : 0)}%`;
}

function number(value: number) {
  return value === null || value === undefined || Number.isNaN(Number(value)) ? "—" : new Intl.NumberFormat().format(value);
}

function statusClass(status?: string) {
  const normalized = (status || "").toLowerCase();
  if (/complete|done|resolved/.test(normalized)) return "success";
  if (/overdue|failed|cancel|urgent|escalat/.test(normalized)) return "danger";
  if (/progress|pending|scheduled|queued|awaiting|sent|open/.test(normalized)) return "pending";
  return "neutral";
}

function severityClass(value?: string) {
  const normalized = (value || "").toLowerCase();
  if (/critical|high|red|urgent|severe/.test(normalized)) return "high";
  if (/confidence|handoff|reschedule/.test(normalized)) return "medium";
  if (/medium|moderate|yellow/.test(normalized)) return "medium";
  if (/low|green|resolved|closed/.test(normalized)) return "low";
  return "neutral";
}

function channelIcon(channel?: string) {
  return /whatsapp/i.test(channel || "") ? <MessageCircle size={14} /> : <MessageSquareText size={14} />;
}

export default App;
