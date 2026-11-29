// Typed API client for the IncidentIQ backend.
//
// The browser only ever holds a bearer session token; no provider secrets are
// exposed to the client. The API base URL is the only
// client-visible config and comes from NEXT_PUBLIC_API_BASE_URL.

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

type RequestOptions = {
  method?: string;
  token?: string | null;
  body?: unknown;
};

/** Map HTTP status codes to user-friendly messages. */
const STATUS_MESSAGES: Record<number, string> = {
  400: "The request was invalid. Please check your input and try again.",
  401: "Your session has expired. Please sign in again.",
  403: "You don't have permission to perform this action.",
  404: "The requested resource was not found.",
  409: "This action conflicts with the current state. Please refresh and try again.",
  413: "The data you submitted is too large.",
  422: "Some of the information provided is invalid.",
  429: "Too many requests. Please wait a moment and try again.",
  500: "Something went wrong on our end. Please try again shortly.",
  502: "The server is temporarily unavailable. Please try again in a moment.",
  503: "The service is currently undergoing maintenance. Please try again later.",
};

/** Extract a human-readable message from a FastAPI error response. */
function describeError(status: number, payload: unknown): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string; loc?: unknown[] };
      if (first?.msg) {
        const field = Array.isArray(first.loc) ? first.loc.at(-1) : undefined;
        return field ? `${field}: ${first.msg}` : first.msg;
      }
    }
  }
  return STATUS_MESSAGES[status] ?? "Something unexpected happened. Please try again.";
}

export async function apiFetch<T>(
  path: string,
  { method = "GET", token = null, body }: RequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers["Authorization"] = `Bearer ${token}`;

  let resp: Response;
  try {
    resp = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Unable to connect to the server. Please check your internet connection and try again.");
  }

  if (resp.status === 204) return undefined as T;

  let payload: unknown = null;
  const text = await resp.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }

  if (!resp.ok) {
    throw new ApiError(resp.status, describeError(resp.status, payload));
  }
  return payload as T;
}

// ---- Shared response types (mirror the backend Pydantic schemas) ----

export type AuthUser = {
  id: string;
  workspace_id: string;
  email: string;
  name: string;
  role: string;
  job_title: string | null;
  avatar_url: string | null;
  email_verified: boolean;
  created_at: string;
};

export type TokenResponse = {
  access_token: string;
  token_type: string;
  expires_in: number;
};

export type Service = {
  id: string;
  workspace_id: string;
  name: string;
  environment: string;
  description: string | null;
  repo_full_name: string | null;
  repo_url: string | null;
  criticality: string | null;
  created_at: string;
  updated_at: string;
};

export type ServiceDependency = {
  id: string;
  workspace_id: string;
  source_service_id: string;
  target_service_id: string;
  dependency_type: string;
  confidence: number | null;
  source: string;
  effective_from: string | null;
  effective_to: string | null;
  created_at: string;
};

// ---- Dependency graph traversal + service map ----

export type GraphNode = {
  id: string;
  name: string;
  environment: string;
  criticality: string | null;
};

export type GraphEdge = {
  source_service_id: string;
  target_service_id: string;
  dependency_type: string;
};

export type DependencyGraph = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  // Each inner list is a set of service ids forming a dependency cycle.
  cycles: string[][];
};

export type NeighborRef = {
  id: string;
  name: string;
  environment: string;
  dependency_type: string | null;
};

export type ServiceNeighborhood = {
  service_id: string;
  direct_dependencies: NeighborRef[]; // services this one relies on
  transitive_dependencies: NeighborRef[];
  direct_dependents: NeighborRef[]; // services that rely on this one
  transitive_dependents: NeighborRef[];
};

export type SystemStatus = {
  api: string;
  env: string;
  database: string;
  version: string;
  providers: Record<string, boolean>;
};

// ---- Events & incidents ----

export const INCIDENT_STATUSES = [
  "New",
  "Triaging",
  "Investigating",
  "Open",
  "Mitigating",
  "Resolved",
  "Closed",
] as const;

export const SEVERITIES = ["critical", "high", "medium", "low"] as const;

// Allowed lifecycle transitions (mirrors app/models/incident.py VALID_TRANSITIONS,
// Used to offer only valid next statuses in the UI.
export const STATUS_TRANSITIONS: Record<string, string[]> = {
  New: ["Triaging", "Investigating", "Closed"],
  Triaging: ["Investigating", "Open", "Closed"],
  Investigating: ["Open", "Mitigating", "Resolved", "Closed"],
  Open: ["Investigating", "Mitigating", "Resolved", "Closed"],
  Mitigating: ["Open", "Resolved", "Closed"],
  Resolved: ["Open", "Closed"],
  Closed: ["Open"],
};

export type Incident = {
  id: string;
  workspace_id: string;
  service_id: string | null;
  title: string;
  description: string | null;
  severity: string;
  status: string;
  service_name: string;
  environment: string | null;
  fingerprint: string | null;
  first_seen_at: string;
  last_seen_at: string;
  event_count: number;
  parent_incident_id: string | null;
  assignee_id: string | null;
  origin: string;
  created_at: string;
  updated_at: string;
};

export type EventRecord = {
  id: string;
  incident_id: string | null;
  service_id: string | null;
  source: string;
  event_type: string;
  external_id: string | null;
  title: string;
  level: string | null;
  culprit: string | null;
  service_name: string;
  environment: string | null;
  release: string | null;
  platform: string | null;
  error_type: string | null;
  error_message: string | null;
  stack_trace: string | null;
  fingerprint: string | null;
  trace_id: string | null;
  occurred_at: string;
  created_at: string;
};

export type TimelineEntry = {
  kind: string;
  timestamp: string;
  title: string;
  detail: string | null;
  source: string | null;
};

export type IncidentDetail = Incident & {
  events: EventRecord[];
  timeline: TimelineEntry[];
};

export type IntakeResult = {
  event_id: string;
  incident_id: string;
  incident_status: string;
  incident_severity: string;
  deduplicated: boolean;
  incident_created: boolean;
};

// ---- Investigations, agent tasks, evidence, audit ----
//
// These mirror app/schemas/investigation.py. The trace surfaces agent activity
// transparently — task summaries, status, delegation rationale, evidence — and
// never exposes hidden chain-of-thought or sensitive prompts.

export type AgentTask = {
  id: string;
  agent_type: string;
  parent_task_id: string | null;
  status: string;
  delegation_reason: string | null;
  schema_version: string | null;
  retry_count: number;
  max_retries: number;
  error_details: string | null;
  duration_ms: number | null;
  input_data: Record<string, unknown> | null;
  output_data: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
};

export type Evidence = {
  id: string;
  source_type: string;
  source_reference: string;
  content_summary: string | null;
  relevance_rationale: string | null;
  redaction_status: string;
  produced_by_task_id: string | null;
  created_at: string;
};

export type Investigation = {
  id: string;
  incident_id: string;
  run_number: number;
  status: string;
  final_summary: string | null;
  model_provider: string | null;
  model_name: string | null;
  plan: {
    strategy?: string;
    // Agents the orchestrator selected to run, and ones it skipped — each with a
    // "deferred" kept for backward compatibility.
    selected?: { agent_type: string; reason: string }[];
    skipped?: { agent_type: string; reason: string }[];
    deferred?: { agent_type: string; reason: string }[];
  } | null;
  iterations_used: number;
  model_calls_used: number;
  tool_calls_used: number;
  max_iterations: number;
  max_model_calls: number;
  max_tool_calls: number;
  max_duration_seconds: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
};

// ---- Investigation findings (related incidents, changes, hypotheses) ----

export type RelatedIncident = {
  id: string;
  related_incident_id: string;
  related_incident_title: string | null;
  related_incident_service: string | null;
  related_incident_severity: string | null;
  related_incident_status: string | null;
  relation_type: string; // duplicate | related | upstream | downstream
  confidence: number | null; // indicative only
  signals: string[] | null;
  rationale: string | null;
  produced_by_task_id: string | null;
  created_at: string;
};

export type ChangeReference = {
  id: string;
  repo_full_name: string;
  change_type: string; // commit | pull_request
  external_id: string;
  title: string | null;
  author: string | null;
  url: string | null;
  changed_files: { filename?: string; status?: string }[] | null;
  changed_at: string | null;
  confidence: number | null; // indicative only
  signals: string[] | null;
  correlation_rationale: string | null;
  is_proof: boolean; // always false — correlation is never proof
  produced_by_task_id: string | null;
  created_at: string;
};

export type Hypothesis = {
  id: string;
  rank: number;
  statement: string;
  rationale: string | null;
  supporting_evidence: string[] | null;
  contradicting_evidence: string[] | null;
  missing_information: string[] | null;
  confidence: number | null; // indicative only
  status: string;
  produced_by_task_id: string | null;
  created_at: string;
};

export type HistoricalMatch = {
  record_id: string;
  source_incident_id: string;
  title: string;
  summary: string;
  root_cause: string | null;
  resolution: string | null;
  service_name: string;
  environment: string | null;
  severity: string;
  incident_type: string | null;
  similarity: number; // indicative only
  has_embedding: boolean;
};

export type InvestigationFindings = {
  related_incidents: RelatedIncident[];
  change_references: ChangeReference[];
  hypotheses: Hypothesis[];
  historical_matches: HistoricalMatch[];
};

export type InvestigationTrace = Investigation & {
  tasks: AgentTask[];
  evidence: Evidence[];
} & InvestigationFindings;

// ---- Knowledge base ----

export type KnowledgeRecord = {
  id: string;
  workspace_id: string;
  source_incident_id: string;
  investigation_id: string | null;
  status: string; // draft | approved | retired
  title: string;
  summary: string;
  root_cause: string | null;
  resolution: string | null;
  lessons_learned: string | null;
  service_name: string;
  environment: string | null;
  severity: string;
  incident_type: string | null;
  tags: string[] | null;
  source_event_count: number | null;
  source_resolved_at: string | null;
  approved_by_user_id: string | null;
  approved_at: string | null;
  has_embedding: boolean;
  created_at: string;
  updated_at: string;
};

export type SimilarRecord = {
  record: KnowledgeRecord;
  similarity: number;
};

// ---- Risk assessment & priority ----

export type RiskFactorDetail = {
  name: string;
  weight_percent: number;
  normalized_value: number | null; // null = unknown
  contribution: number;
  is_unknown: boolean;
};

export type RiskAssessment = {
  id: string;
  incident_id: string;
  investigation_id: string | null;
  score: number; // 0–100
  priority: string; // P1–P4
  effective_priority: string; // after override, if any
  factors: RiskFactorDetail[];
  unknown_factors: string[];
  missing_data_policy: string;
  config_version: string;
  is_override: boolean;
  override_priority: string | null;
  override_rationale: string | null;
  override_by_user_id: string | null;
  created_at: string;
};

export type RiskAssessmentSummary = {
  score: number;
  priority: string;
  effective_priority: string;
  is_override: boolean;
  unknown_factor_count: number;
};

export type RiskConfig = {
  weights: Record<string, number>;
  thresholds: Record<string, number>;
  missing_data_policy: string;
  version: string;
};

export type RiskHistory = {
  assessments: RiskAssessment[];
};

export const PRIORITY_LABELS: Record<string, string> = {
  P1: "Critical",
  P2: "High",
  P3: "Medium",
  P4: "Low",
};

export const FACTOR_LABELS: Record<string, string> = {
  service_criticality: "Service Criticality",
  user_impact: "User Impact",
  error_rate: "Error Rate",
  availability_impact: "Availability Impact",
  incident_duration: "Incident Duration",
  dependency_impact: "Dependency Impact",
};

// ---- Response & reporting ----

export type RemediationPlan = {
  id: string;
  incident_id: string;
  investigation_id: string;
  title: string;
  description: string;
  expected_benefit: string | null;
  risk_assessment: string | null;
  prerequisites: string[] | null;
  verification_steps: string[] | null;
  rollback_considerations: string | null;
  rank: number;
  confidence: number | null;
  status: string;
  produced_by_task_id: string | null;
  created_at: string;
};

export type ActionLog = {
  id: string;
  incident_id: string;
  investigation_id: string | null;
  action_type: string;
  action_details: Record<string, unknown>;
  decision: string;
  decided_by_user_id: string | null;
  decided_at: string | null;
  decision_rationale: string | null;
  execution_outcome: string;
  execution_error: string | null;
  external_reference: string | null;
  external_url: string | null;
  created_at: string;
};

export type IncidentNote = {
  id: string;
  incident_id: string;
  author_id: string;
  kind: string; // note | correction | resolution
  content: string;
  is_resolution_evidence: boolean;
  created_at: string;
  updated_at: string;
};

export type ReportSection = {
  heading: string;
  content: string;
  kind: string; // fact | hypothesis | recommendation | note | resolution
};

export type InvestigationReport = {
  report_title: string;
  executive_summary: string;
  sections: ReportSection[];
  timeline_summary: string;
  severity: string;
  risk_score: number | null;
  risk_priority: string | null;
  affected_services: string[];
  related_incident_count: number;
  hypothesis_count: number;
  recommendation_count: number;
  uncertainty_explanation: string;
  execution_summary: string;
  is_postmortem: boolean;
  evidence_refs: string[];
};

export type AuditEvent = {
  id: string;
  actor_kind: string;
  actor_id: string | null;
  actor_label: string | null;
  operation: string;
  target_type: string | null;
  target_id: string | null;
  outcome: string;
  correlation_id: string | null;
  metadata: Record<string, unknown> | null;
  message: string | null;
  created_at: string;
};

// ---- Notifications, alerts, feedback ----

export type NotificationRecord = {
  id: string;
  workspace_id: string;
  incident_id: string | null;
  investigation_id: string | null;
  action_id: string | null;
  channel: string;
  kind: string;
  recipient: string;
  subject: string | null;
  body: string;
  delivery_status: string;
  retry_count: number;
  max_retries: number;
  delivery_error: string | null;
  provider_message_id: string | null;
  sent_at: string | null;
  created_at: string;
};

export type AlertSignal = {
  id: string;
  workspace_id: string;
  service_id: string | null;
  incident_id: string | null;
  source: string;
  source_id: string | null;
  alert_name: string;
  severity: string;
  description: string | null;
  metric_name: string | null;
  metric_value: number | null;
  threshold: number | null;
  status: string;
  service_name: string | null;
  environment: string | null;
  occurred_at: string | null;
  created_at: string;
};

export type FeedbackRecord = {
  id: string;
  workspace_id: string;
  incident_id: string;
  investigation_id: string | null;
  author_id: string;
  feedback_type: string;
  content: string;
  status: string; // draft | approved | retired
  is_indexed: boolean;
  approved_by_user_id: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
};

// ---- Anomaly detection & reliability analytics ----

export type AnomalyRecord = {
  id: string;
  workspace_id: string;
  service_id: string | null;
  incident_id: string | null;
  service_name: string;
  environment: string | null;
  category: string;
  anomaly_score: number;
  threshold: number;
  baseline_mean: number;
  baseline_stddev: number;
  observed_value: number;
  baseline_window_hours: number;
  baseline_data_points: number;
  status: string;
  description: string | null;
  detected_at: string | null;
  created_at: string;
};

export type SeverityBreakdown = {
  critical: number;
  high: number;
  medium: number;
  low: number;
};

export type ServiceIncidentSummary = {
  service_name: string;
  total_incidents: number;
  open_incidents: number;
  severity_breakdown: SeverityBreakdown;
  avg_resolution_hours: number | null;
  recurrence_count: number;
};

export type DailyTrend = {
  date: string;
  total: number;
  critical: number;
  high: number;
  medium: number;
  low: number;
};

export type ReliabilityOverview = {
  total_incidents: number;
  open_incidents: number;
  resolved_incidents: number;
  severity_breakdown: SeverityBreakdown;
  service_summaries: ServiceIncidentSummary[];
  daily_trend: DailyTrend[];
  active_anomaly_count: number;
  mttr_hours: number | null;
  mttd_hours: number | null;
  investigated_count: number;
  investigation_rate: number | null;
};

// ---- Integration settings ----

export type IntegrationRecord = {
  id: string;
  workspace_id: string;
  provider: string;
  connected_account: string | null;
  permission_scope: string | null;
  connection_status: string;
  has_credential: boolean;
  created_at: string;
  updated_at: string;
};

export type IntegrationTestResult = {
  success: boolean;
  message: string;
  details: Record<string, unknown> | null;
};

export type WebhookUrlInfo = {
  webhook_url: string;
  workspace_id: string;
};

export type GitHubRepo = {
  full_name: string;
  private: boolean;
  default_branch: string;
  description: string | null;
};

export type RepoAccessCheck = {
  accessible: boolean;
  full_name?: string;
  private?: boolean;
  default_branch?: string;
  reason?: string;
};

export const INTEGRATION_PROVIDERS = [
  "sentry",
  "github",
  "slack",
  "smtp",
] as const;

export const ANOMALY_STATUSES = [
  "detected",
  "promoted",
  "acknowledged",
  "dismissed",
] as const;

export const NOTIFICATION_CHANNELS = ["slack", "email", "in_app"] as const;
export const ALERT_SEVERITIES = ["critical", "warning", "info"] as const;
export const FEEDBACK_TYPES = [
  "correction",
  "confirmed_root_cause",
  "resolution_outcome",
  "general",
] as const;
