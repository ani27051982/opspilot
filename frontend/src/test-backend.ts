// Author: Animesh Kumar Dubey
import { vi } from "vitest";
import type { AgentRun, Alert, AnomalyReport, Change, Evidence, IncidentDetail, IncidentLine, IncidentPage, Overview, Proposal, Reliability, Result, Run, Service } from "./api";

/** The signed-in person; a test sets the roles. */
export const auth = {
  token: "token-1",
  tokenParsed: undefined as Record<string, unknown> | undefined,
  init: vi.fn(async () => true),
  updateToken: vi.fn(async () => true),
  logout: vi.fn(async () => undefined),
};

export class FakeKeycloak {
  get token() {
    return auth.token;
  }
  get tokenParsed() {
    return auth.tokenParsed;
  }
  init = auth.init;
  updateToken = auth.updateToken;
  logout = auth.logout;
}

export const signIn = (...roles: string[]) => {
  auth.tokenParsed = { preferred_username: "ravi", tenant: "northwind", realm_access: { roles: ["viewer", ...roles] } };
};

type Call = { method: string; path: string; query: URLSearchParams; headers: Record<string, string>; body: unknown };
type Answer = unknown | ((call: Call) => unknown);

export const refuse = (status: number, body?: unknown) => new Response(body === undefined ? "gone" : JSON.stringify(body), { status });

/** Replaces the network. Routes read "GET /incidents". A list of answers is used up one by one, and its last one stays. */
export function backend(routes: Record<string, Answer[]>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const [path, query] = url.replace("/api/v1", "").split("?");
    const call = {
      method: init.method ?? "GET",
      path,
      query: new URLSearchParams(query),
      headers: init.headers as Record<string, string>,
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    };
    calls.push(call);
    const answers = routes[`${call.method} ${path}`];
    if (!answers) return refuse(404, { detail: `No such route in this test: ${call.method} ${path}` });
    const next = answers.length > 1 ? answers.shift() : answers[0];
    const answer = typeof next === "function" ? await next(call) : next;
    if (answer instanceof Error) throw answer;
    return answer instanceof Response ? answer : new Response(JSON.stringify(answer), { status: 200 });
  });
  return { calls, of: (route: string) => calls.filter((call) => `${call.method} ${call.path}` === route) };
}

export const soon = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();

const AT = "2026-12-20T10:00:00Z";
export const after = (minutes: number) => new Date(Date.parse(AT) + minutes * 60_000).toISOString();

export const line = (changes: Partial<IncidentLine> = {}): IncidentLine => ({
  id: "i-1", number: "INC-1001", service: "checkout-api", title: "Checkout is slow", severity: "SEV1", status: "READY",
  rootService: "payments-api", rootCause: "BAD_DEPLOY", assignee: null, outcome: null, openedAt: soon(-20), closedAt: null, alerts: 14, firing: 2, ...changes,
});
export const page = (incidents: IncidentLine[], total = incidents.length): IncidentPage => ({ incidents, total, page: 0, pages: Math.ceil(total / 25) });

export const proposal: Proposal = {
  action: "ROLLBACK", service: "payments-api", parameters: {}, risk: "LOW", reason: "The errors began with version 2.18.4.",
  expected: "Errors go back to normal.", evidence: ["E2"], runbook: "RB-01",
};
export const result = (changes: Partial<Result> = {}): Result => ({
  status: "DONE", summary: "Checkout fails", story: "A deployment broke payments.", rootService: "payments-api", rootCause: "BAD_DEPLOY",
  rootCauseTitle: "A bad deployment", confidence: 0.91,
  hypotheses: [{ cause: "BAD_DEPLOY", title: "A bad deployment", explanation: "Errors began two minutes later.", confidence: 0.91, evidence: ["E1", "E2"] }],
  evidence: [{ id: "E1", kind: "METRIC", service: "payments-api", text: "Failing requests rose to 18%" }, { id: "E2", kind: "CHANGE", service: "payments-api", text: "Version 2.18.4 was deployed" }],
  runbooks: [{ id: "RB-01#2", title: "Roll back", text: "Return to the version before.", similarity: 0.8 }],
  similarIncidents: [], proposal,
  checks: [{ name: "sure enough", passed: true, detail: "0.91" }, { name: "complete", passed: false, detail: "Traces were missing" }],
  modelCalls: 5, ...changes,
});
export const run = (changes: Partial<Run> = {}): Run => ({
  runId: "r-1", status: "DONE", requestedBy: "system", startedAt: AT, finishedAt: after(1), reason: null,
  steps: [{ agent: "triage", summary: "Two services complain", evidence: ["E1"], at: after(0.2) }], result: result(), ...changes,
});
export const alert = (changes: Partial<Alert> = {}): Alert => ({
  id: "a-1", source: "prometheus", service: "checkout-api", name: "SlowRequests", severity: "CRITICAL", status: "FIRING", summary: "p95 is 2100 ms",
  startedAt: AT, resolvedAt: null, ...changes,
});
export const change = (changes: Partial<Change> = {}): Change => ({
  id: "c-1", number: "CHG-1", incidentId: "i-1", service: "payments-api", action: "ROLLBACK", parameters: {}, risk: "LOW",
  reason: "The errors began with version 2.18.4.", requester: "mona", own: false, byAgents: true, status: "WAITING_APPROVAL", detail: null,
  approvalsNeeded: 1, approvals: [],
  simulation: { helps: true, lookAheadSeconds: 300, affected: ["checkout-api"], warnings: ["There is one replica"], signals: [{ name: "error_rate", limit: 0.05, without: 0.18, with: 0.01 }, { name: "replicas", limit: null, without: 3, with: 3 }] },
  stateBefore: null, stateAfter: null, health: null, requestedAt: AT, expiresAt: soon(20), finishedAt: null, ...changes,
});
export const detail = (incident: Partial<IncidentLine> = {}, changes: Partial<IncidentDetail> = {}): IncidentDetail => ({
  incident: line(incident), note: null, closedBy: null, quietSince: null, alerts: [alert(), alert({ id: "a-2", name: "Errors", status: "RESOLVED" })],
  investigations: [run()], changes: [], timeline: [{ at: AT, kind: "ALERT", actor: "prometheus", text: "SlowRequests on checkout-api" }], ...changes,
});
export const overview = (changes: Partial<Overview> = {}): Overview => ({
  at: AT, open: 3, serious: 1, needPerson: 1, waitForApproval: 2, changes: 8, verified: 6, undone: 1, medianMinutes: 41.6, agentsAnswer: true, sandboxAnswers: true,
  freeze: { frozen: false, reason: null, changedBy: null, changedAt: null },
  hours: Array.from({ length: 24 }, (_, i) => ({ hour: new Date(Date.UTC(2026, 11, 19, 11 + i)).toISOString(), alerts: i % 5 === 0 ? 0 : i, incidents: i % 7 === 6 ? 1 : 0 })), ...changes,
});
export const services: Service[] = [
  { name: "checkout-api", team: "shop", tier: 1, language: "Java", dependsOn: ["payments-api"], edited: false, updatedBy: "pipeline" },
  { name: "payments-api", team: "money", tier: 1, language: null, dependsOn: ["ledger"], edited: true, updatedBy: "ada" },
  { name: "ledger", team: "money", tier: 2, language: "Go", dependsOn: [], edited: false, updatedBy: "pipeline" },
];
export const graph = {
  services: services.map(({ name, team, tier }) => ({ name, team, tier })),
  calls: services.flatMap((s) => s.dependsOn.map((to) => ({ from: s.name, to }))),
};
const points = (from: number, step: number) => Array.from({ length: 30 }, (_, i) => ({ at: after(i * 2), value: from + i * step }));
export const evidence = (changes: Partial<Evidence> = {}): Evidence => ({
  service: "checkout-api", from: AT, to: after(60),
  signals: [{ name: "disk_usage", points: points(1, 0) }, { name: "latency_p95_ms", points: points(200, 60) }, { name: "error_rate", points: points(0, 0.006) }],
  changes: [{ kind: "DEPLOYMENT", at: after(30), version: "2.18.4", previous_version: "2.18.3", summary: "Version 2.18.4", by: "pipeline" }, { kind: "CONFIG", at: after(-30), version: "", previous_version: "", summary: "DB_POOL_SIZE is 5", by: "mona" }],
  complaints: [{ line: "Connection is not available", level: "ERROR", times: 1204, first: AT, last: after(59) }],
  calls: [{ service: "payments-api", calls: 5000, failing: 0.183, p95: 1900 }],
  anomaly: { model: "anomaly:1", score: 6.5, reasons: ["failing requests", "response time"] }, ...changes,
});
export const agentRun = (changes: Partial<AgentRun> = {}): AgentRun => ({
  runId: "r-1", incidentId: "i-1", number: "INC-1001", title: "Checkout is slow", status: "DONE", requestedBy: "system", startedAt: AT, finishedAt: after(0.2), reason: null,
  rootCauseTitle: "A bad deployment", confidence: 0.91, modelCalls: 5, ...changes,
});
export const anomaly: AnomalyReport = { version: 1, framework: "PyTorch", trainedOn: 20_000, testedOn: 10_000, falseAlarms: 0.0014, found: { "memory leak": 1 } };
export const reliability: Reliability = {
  services: [{ service: "checkout-api", incidents: 4, sev1: 1, alerts: 220, medianMinutes: 35, longestMinutes: 190 }],
  causes: [{ cause: "BAD_DEPLOY", incidents: 3, medianMinutes: 30 }],
  changes: [{ action: "ROLLBACK", total: 4, worked: 3, undone: 1, proposedByAgents: 4 }],
  weeks: [{ week: "2026-12-14T00:00:00Z", incidents: 4 }],
};
