// Author: Animesh Kumar Dubey
import Keycloak from "keycloak-js";

declare global {
  interface Window {
    /** Written by /config.js, which the web server fills in at its start. */
    CONSOLE_SETTINGS: { oidcUrl: string; realm: string; clientId: string };
  }
}

const { oidcUrl, realm, clientId } = window.CONSOLE_SETTINGS;
export const keycloak = new Keycloak({ url: oidcUrl, realm, clientId });

export type Severity = "SEV1" | "SEV2" | "SEV3" | "SEV4";
export type IncidentStatus = "INVESTIGATING" | "READY" | "NEEDS_PERSON" | "CHANGING" | "MONITORING" | "CLOSED";
export type Outcome = "FIXED" | "RECOVERED" | "FALSE_ALARM" | "DUPLICATE";
export type Action = "ROLLBACK" | "RESTART" | "SCALE" | "SET_CONFIG";
export type Risk = "LOW" | "MEDIUM" | "HIGH";
export type ChangeStatus =
  | "REQUESTED" | "SIMULATING" | "WAITING_APPROVAL" | "APPROVED" | "RUNNING" | "CHECKING" | "UNDOING" | "DENIED"
  | "SIMULATION_FAILED" | "REJECTED" | "EXPIRED" | "VERIFIED" | "UNDONE" | "NEEDS_PERSON";
export type Freeze = { frozen: boolean; reason: string | null; changedBy: string | null; changedAt: string | null };
export type Hour = { hour: string; alerts: number; incidents: number };
export type Overview = {
  at: string;
  open: number;
  serious: number;
  needPerson: number;
  waitForApproval: number;
  changes: number;
  verified: number;
  undone: number;
  medianMinutes: number | null;
  agentsAnswer: boolean;
  sandboxAnswers: boolean;
  freeze: Freeze;
  hours: Hour[];
};
export type IncidentLine = {
  id: string;
  number: string;
  service: string;
  title: string;
  severity: Severity;
  status: IncidentStatus;
  rootService: string | null;
  rootCause: string | null;
  assignee: string | null;
  outcome: Outcome | null;
  openedAt: string;
  closedAt: string | null;
  alerts: number;
  firing: number;
};
export type IncidentPage = { incidents: IncidentLine[]; total: number; page: number; pages: number };
export type Alert = {
  id: string;
  source: string;
  service: string;
  name: string;
  severity: "CRITICAL" | "WARNING" | "INFO";
  status: "FIRING" | "RESOLVED";
  summary: string;
  startedAt: string;
  resolvedAt: string | null;
};
export type Step = { agent: string; summary: string; evidence: string[]; at: string };
export type Parameters = Record<string, string | number>;
export type Proposal = {
  action: Action;
  service: string;
  parameters: Parameters;
  risk: Risk;
  reason: string;
  expected: string;
  evidence: string[];
  runbook: string | null;
};
export type Passage = { id: string; title: string; text: string; similarity: number; outcome?: string | null };
export type Result = {
  status: "DONE" | "NEEDS_PERSON";
  summary: string;
  story: string;
  rootService: string;
  rootCause: string;
  rootCauseTitle: string;
  confidence: number;
  hypotheses: { cause: string; title: string; explanation: string; confidence: number; evidence: string[] }[];
  evidence: { id: string; kind: string; service: string; text: string }[];
  runbooks: Passage[];
  similarIncidents: Passage[];
  proposal: Proposal | null;
  checks: { name: string; passed: boolean; detail: string }[];
  modelCalls: number;
};
export type Run = {
  runId: string;
  status: "RUNNING" | "DONE" | "NEEDS_PERSON" | "FAILED" | "TIMED_OUT";
  requestedBy: string;
  startedAt: string;
  finishedAt: string | null;
  reason: string | null;
  steps: Step[];
  result: Result | null;
};
export type State = { version?: string; replicas?: number; config?: Parameters };
export type Simulation = {
  helps: boolean;
  lookAheadSeconds: number;
  affected: string[];
  warnings: string[];
  signals: { name: string; limit: number | null; without: number; with: number }[];
};
export type Change = {
  id: string;
  number: string;
  incidentId: string;
  service: string;
  action: Action;
  parameters: Parameters;
  risk: Risk;
  reason: string;
  requester: string;
  own: boolean;
  byAgents: boolean;
  status: ChangeStatus;
  detail: string | null;
  approvalsNeeded: number;
  approvals: { person: string; approved: boolean; note: string | null; at: string }[];
  simulation: Simulation | null;
  stateBefore: State | null;
  stateAfter: State | null;
  health: { healthy: boolean; signals: { name: string; value: number; limit: number; ok: boolean }[] } | null;
  requestedAt: string;
  expiresAt: string;
  finishedAt: string | null;
};
export type IncidentDetail = {
  incident: IncidentLine;
  note: string | null;
  closedBy: string | null;
  quietSince: string | null;
  alerts: Alert[];
  investigations: Run[];
  changes: Change[];
  timeline: { at: string; kind: string; actor: string; text: string }[];
};
export type AgentRun = {
  runId: string;
  incidentId: string;
  number: string;
  title: string;
  status: Run["status"];
  requestedBy: string;
  startedAt: string;
  finishedAt: string | null;
  reason: string | null;
  rootCauseTitle: string | null;
  confidence: number | null;
  modelCalls: number | null;
};
export type Service = { name: string; team: string; tier: number; language: string | null; dependsOn: string[]; edited: boolean; updatedBy: string };
export type Impact = { service: string; tier: number; distance: number; path: string[] };
export type Point = { at: string; value: number };
export type Evidence = {
  service: string;
  from: string;
  to: string;
  signals: { name: string; points: Point[] }[];
  changes: { kind: string; at: string; version: string; previous_version: string; summary: string; by: string }[];
  complaints: { line: string; level: string; times: number; first: string; last: string }[];
  calls: { service: string; calls: number; failing: number; p95: number }[];
  anomaly: { model: string; score: number; reasons: string[] } | null;
};
export type LogLine = { service: string; at: string; level: string; body: string };
export type AnomalyReport = { version: number; framework: string; trainedOn: number; testedOn: number; falseAlarms: number; found: Record<string, number> };
export type Reliability = {
  services: { service: string; incidents: number; sev1: number; alerts: number; medianMinutes: number; longestMinutes: number }[];
  causes: { cause: string; incidents: number; medianMinutes: number }[];
  changes: { action: Action; total: number; worked: number; undone: number; proposedByAgents: number }[];
  weeks: { week: string; incidents: number }[];
};
export type AuditEntry = { seq: number; at: string; actor: string; action: string; subject: string; details: string; hash: string };
export type AuditCheck = { intact: boolean; entries: number; brokenAt: number | null };
export type Archived = { fromSeq: number; toSeq: number; objectKey: string; sha256: string; archivedAt: string };

/** What the API said when it refused, in words for the person at the screen. */
export class ApiError extends Error {
  constructor(status: number, detail?: string) {
    super(detail ?? (status === 429 ? "Too many requests. Wait a moment and try again." : `The service answered ${status}`));
    this.name = "ApiError";
  }
}

/** Realm roles from the signed-in person's token. They only decide what is shown; the API checks each call. */
export function has(...wanted: string[]): boolean {
  const roles: unknown = keycloak.tokenParsed?.realm_access?.roles;
  return Array.isArray(roles) && wanted.some((role) => roles.includes(role));
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  await keycloak.updateToken(30);
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    headers: { ...(init.headers as Record<string, string> | undefined), Authorization: `Bearer ${keycloak.token}` },
  });
  if (response.ok) return response;
  let detail: unknown;
  try {
    detail = (await response.json()).detail;
  } catch {
    // Not a problem description; the status alone has to do.
  }
  throw new ApiError(response.status, typeof detail === "string" ? detail : undefined);
}

export async function get<T>(path: string): Promise<T> {
  return (await call(path)).json();
}

async function send<T>(method: string, path: string, body: unknown): Promise<T> {
  const response = await call(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}
export const post = <T>(path: string, body: unknown = {}) => send<T>("POST", path, body);
export const put = <T>(path: string, body: unknown) => send<T>("PUT", path, body);

/** Files need the token too, so a plain link would not work. */
export async function download(path: string, name: string): Promise<void> {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await (await call(path)).blob());
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}
