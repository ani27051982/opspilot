// Author: Animesh Kumar Dubey
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { after, agentRun, anomaly, auth, backend, evidence, graph, line, overview, page, refuse, reliability, services, signIn } from "./test-backend";

vi.mock("keycloak-js", async () => ({ default: (await import("./test-backend")).FakeKeycloak }));

import { App } from "./App";
import { signal } from "./format";

const open = async (path: string, title: string) => {
  window.location.hash = `#/${path}`;
  render(<App />);
  await screen.findByRole("heading", { name: title, level: 1 });
};
beforeEach(() => signIn("responder", "approver", "platform-admin", "auditor"));

it("shows the numbers and the most serious incidents first", async () => {
  const api = backend({ "GET /overview": [overview()], "GET /incidents": [page([line(), line({ id: "i-2", number: "INC-1002", severity: "SEV3", status: "NEEDS_PERSON", rootService: null, assignee: "mona", firing: 0 })])] });
  await open("", "Incident intelligence");
  const numbers = await screen.findByRole("region", { name: "Incident numbers" });
  expect(numbers).toHaveTextContent("1 of severity 1 or 2");
  expect(numbers).toHaveTextContent("42 min");
  expect(numbers).toHaveTextContent("In 7 days 75% of 8 changes helped, 1 undone");
  expect(await screen.findByRole("link", { name: "INC-1001" })).toHaveAttribute("href", "#/incidents/i-1");
  expect(screen.getByText("Starts in payments-api")).toBeVisible();
  expect(screen.getByText("With mona")).toBeVisible();
  expect(screen.getByText("2 still on")).toBeVisible();
  expect(screen.getByText("All quiet")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(api.of("GET /incidents")[0].headers.Authorization).toBe("Bearer token-1");
});

it("says so when the agents or the sandbox are away, and when there is nothing to count", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  backend({
    "GET /overview": [overview({ agentsAnswer: false, sandboxAnswers: false, serious: 0, changes: 0, medianMinutes: null }), overview({ medianMinutes: 60 * 50 })],
    "GET /incidents": [page([])],
  });
  await open("", "Incident intelligence");
  expect(await screen.findByText(/The agents do not answer/)).toBeVisible();
  expect(screen.getByText(/The sandbox does not answer/)).toBeVisible();
  expect(screen.getByText("None yet")).toBeVisible();
  expect(screen.getByText("No change ran in 7 days")).toBeVisible();
  expect(screen.getByText("None of severity 1 or 2")).toBeVisible();
  expect(await screen.findByText("Nothing is wrong right now.")).toBeVisible();
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(screen.getByText("2 days")).toBeVisible();
});

it("stops all changes and allows them again", async () => {
  const frozen = { frozen: true, reason: "Release night", changedBy: "ravi", changedAt: "2026-12-20T10:00:00Z" };
  const api = backend({
    "GET /overview": [overview(), overview({ freeze: frozen }), overview({ freeze: { ...frozen, frozen: false } })],
    "GET /incidents": [page([])],
    "PUT /freeze": [refuse(403, { detail: "Not now" }), {}],
  });
  await open("", "Incident intelligence");
  const stop = await screen.findByRole("button", { name: "Stop all changes" });
  expect(stop).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Why"), "Release night");
  await userEvent.click(stop);
  expect(await screen.findByText("Not now")).toBeVisible();
  await userEvent.click(stop);
  expect(await screen.findByText(/All changes are stopped since .*Release night/)).toBeVisible();
  expect(api.of("PUT /freeze")[1].body).toEqual({ frozen: true, reason: "Release night" });
  await userEvent.type(screen.getByLabelText("Why"), "All is well");
  await userEvent.click(screen.getByRole("button", { name: "Allow changes again" }));
  expect(await screen.findByText(/ravi allowed them/)).toBeVisible();
  expect(api.of("PUT /freeze")[2].body).toEqual({ frozen: false, reason: "All is well" });
});

it("leaves the brake to those who may use it", async () => {
  signIn();
  backend({ "GET /overview": [overview()], "GET /incidents": [page([])] });
  await open("", "Incident intelligence");
  expect(await screen.findByText("Everybody on call can stop them.")).toBeVisible();
  signIn("responder");
  backend({ "GET /overview": [overview({ freeze: { frozen: true, reason: "x", changedBy: "ravi", changedAt: after(0) } })], "GET /incidents": [page([])] });
  await open("", "Incident intelligence").catch(() => undefined);
  expect(await screen.findByText("A platform admin can allow them again.")).toBeVisible();
});

it("reads the bars with the pointer and the keyboard", async () => {
  backend({ "GET /overview": [overview()], "GET /incidents": [page([])] });
  await open("", "Incident intelligence");
  const chart = await screen.findByRole("img", { name: /last 24 hours/ });
  chart.getBoundingClientRect = () => ({ left: 0, width: 720 }) as DOMRect;
  fireEvent.pointerMove(chart, { clientX: 720 });
  expect(document.querySelector(".tip")).toHaveTextContent("23 New alerts0 Incidents");
  fireEvent.pointerLeave(chart);
  expect(document.querySelector(".tip")).toBeNull();
  fireEvent.keyDown(chart, { key: "ArrowLeft" });
  fireEvent.keyDown(chart, { key: "ArrowLeft" });
  expect(document.querySelector(".tip")).toHaveTextContent("22 New alerts");
  fireEvent.keyDown(chart, { key: "a" });
  fireEvent.blur(chart);
  expect(document.querySelector(".tip")).toBeNull();
  chart.getBoundingClientRect = () => ({ left: 0, width: 0 }) as DOMRect;
  fireEvent.pointerMove(chart, { clientX: 0 });
  expect(document.querySelector(".tip")).not.toBeNull();
});

it("filters and pages through the incidents", async () => {
  const closed = line({ id: "i-9", number: "INC-7", status: "CLOSED", outcome: "FALSE_ALARM", closedAt: "2026-12-20T11:00:00Z" });
  const api = backend({ "GET /incidents": [({ query }: { query: URLSearchParams }) => (query.get("status") === "CLOSED" ? { ...page([closed], 60), page: Number(query.get("page")) } : page([]))], "GET /services": [services] });
  await open("incidents", "What is going wrong");
  expect(await screen.findByText("There is no such incident.")).toBeVisible();
  expect(screen.getByText("Page 1 of 1, 0 incidents")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Closed" }));
  expect(await screen.findByText("Closed, false alarm")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(await screen.findByText("Page 2 of 3, 60 incidents")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(await screen.findByText("Page 1 of 3, 60 incidents")).toBeVisible();
  await screen.findByRole("option", { name: "ledger" });
  await userEvent.selectOptions(screen.getByLabelText("Service"), "ledger");
  await waitFor(() => expect(api.of("GET /incidents").at(-1)!.query.get("service")).toBe("ledger"));
});

it("shows what a service says, with its deployments as lines", async () => {
  const api = backend({ "GET /services": [services], "GET /services/checkout-api/evidence": [evidence()], "GET /logs": [{ lines: [{ service: "ledger", at: after(1), level: "WARN", body: "timeout after 3 s" }] }, { lines: [] }] });
  await open("evidence", "What the services say");
  expect(await screen.findByText(/Something is unusual here \(6.5 times the border\): failing requests, response time\./)).toBeVisible();
  const titles = (await screen.findAllByRole("img")).map((chart) => chart.getAttribute("aria-label"));
  expect(titles[0]).toMatch(/^Failing requests from .* now 17.4%$/);
  expect(titles[1]).toMatch(/^Response time.* now 1,940 ms$/);
  expect(titles[2]).toMatch(/^Disk usage/);
  const chart = screen.getAllByRole("img")[1];
  expect(chart.querySelectorAll(".mark")).toHaveLength(1);
  chart.getBoundingClientRect = () => ({ left: 0, width: 420 }) as DOMRect;
  fireEvent.pointerMove(chart, { clientX: 52 });
  expect(document.querySelector(".tip")).toHaveTextContent("200 ms");
  expect(screen.getByText("Connection is not available")).toBeVisible();
  expect(screen.getByText("18.3%")).toBeVisible();
  expect(screen.getByText("Version 2.18.4, by pipeline")).toBeVisible();
  const search = screen.getByRole("button", { name: "Search" });
  expect(search).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Words in the line"), "timeout");
  await userEvent.click(search);
  expect(await screen.findByText(/timeout after 3 s/)).toBeVisible();
  expect(api.of("GET /logs")[0].query.toString()).toBe("text=timeout&minutes=60&service=checkout-api");
  await userEvent.click(screen.getByLabelText("In all services"));
  expect(await screen.findByText("No line holds these words.")).toBeVisible();
  expect(api.of("GET /logs")[1].query.get("service")).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Time"), "360");
  await waitFor(() => expect(api.of("GET /services/checkout-api/evidence").at(-1)!.query.get("minutes")).toBe("360"));
});

it("says plainly when a service is quiet, and changes the service", async () => {
  const quiet = evidence({ service: "ledger", signals: [{ name: "cpu", points: [{ at: after(0), value: 0 }] }], changes: [], complaints: [], calls: [], anomaly: { model: "anomaly:1", score: 0.97, reasons: ["traffic"] } });
  backend({ "GET /services": [services], "GET /services/ledger/evidence": [quiet], "GET /services/checkout-api/evidence": [evidence({ signals: [], anomaly: { model: "anomaly:1", score: 1, reasons: [] } })] });
  await open("evidence/ledger", "What the services say");
  expect(await screen.findByText(/The signals look as they usually do/)).toBeVisible();
  expect(screen.getByText("No warning and no error.")).toBeVisible();
  expect(screen.getByText("It called no other service in the last hour.")).toBeVisible();
  expect(screen.getByText("Nothing was changed.")).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText("Service"), "checkout-api");
  expect(await screen.findByText("This service said nothing in this time.")).toBeVisible();
  expect(screen.getByText(/1 times the border\): many signals a little\./)).toBeVisible();
});

it("has nothing to show without services", async () => {
  backend({ "GET /services": [[]], "GET /service-map": [{ services: [], calls: [] }] });
  await open("evidence", "What the services say");
  expect(await screen.findByText("No service is registered yet.")).toBeVisible();
  act(() => { window.location.hash = "#/services"; });
  expect(await screen.findByText("Choose a service to see who notices when it fails.")).toBeVisible();
});

it("lists what the agents did and how good the signal model is", async () => {
  backend({ "GET /agent-runs": [[agentRun(), agentRun({ runId: "r-2", status: "RUNNING", finishedAt: null, rootCauseTitle: null, confidence: null, modelCalls: null }), agentRun({ runId: "r-3", status: "TIMED_OUT", reason: "No answer within 90 s" })]], "GET /models": [{ anomaly }] });
  await open("agents", "What the agents found out");
  const rows = await screen.findAllByRole("row");
  expect(rows[1]).toHaveTextContent("Found the causeA bad deployment91%5 times12 s");
  expect(rows[2]).toHaveTextContent("RunningNoneRunning");
  expect(rows[3]).toHaveTextContent("No answer within 90 s");
  expect(await screen.findByText(/on 20,000 ordinary windows of five minutes\. On 10,000 others it raised a false alarm in 0.14%/)).toBeVisible();
  expect(screen.getByText("Memory leak")).toBeVisible();
});

it("says when the agents had nothing to do", async () => {
  backend({ "GET /agent-runs": [[]], "GET /models": [{ anomaly }] });
  await open("agents", "What the agents found out");
  expect(await screen.findByText("The agents had nothing to do yet.")).toBeVisible();
});

it("draws who calls whom and marks who notices a failure", async () => {
  const saved = [services[0], services[1], { ...services[2], team: "ledger team", tier: 1, dependsOn: ["checkout-api"], edited: true, updatedBy: "ravi" }];
  const api = backend({
    "GET /services": [services, saved],
    "GET /service-map": [graph],
    "GET /services/ledger/impact": [{ impact: [{ service: "payments-api", tier: 1, distance: 1, path: ["payments-api", "ledger"] }, { service: "checkout-api", tier: 1, distance: 2, path: ["checkout-api", "payments-api", "ledger"] }] }],
    "GET /incidents": [page([line(), line()])],
    "PUT /services/ledger": [refuse(409, { detail: "That would be a circle" }), {}],
  });
  await open("services/ledger", "Which service calls which");
  const map = await screen.findByRole("group", { name: "Services and the calls between them" });
  await waitFor(() => expect(map.querySelectorAll(".wire.hot")).toHaveLength(2));
  expect(map.querySelector(".chosen")).toHaveTextContent("ledgerTier 2, money");
  expect(screen.getByText("checkout-api calls payments-api calls ledger")).toBeVisible();
  expect(await screen.findByRole("link", { name: "2 open incidents" })).toHaveAttribute("href", "#/incidents/i-1");
  const save = screen.getByRole("button", { name: "Save" });
  await userEvent.clear(screen.getByLabelText("Team"));
  expect(save).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Team"), "ledger team");
  await userEvent.selectOptions(screen.getByLabelText("Tier"), "1");
  await userEvent.click(screen.getByLabelText("payments-api"));
  await userEvent.click(screen.getByLabelText("payments-api"));
  await userEvent.click(screen.getByLabelText("checkout-api"));
  await userEvent.click(save);
  expect(await screen.findByText("That would be a circle")).toBeVisible();
  await userEvent.click(save);
  await waitFor(() => expect(api.of("PUT /services/ledger")).toHaveLength(2));
  expect(api.of("PUT /services/ledger")[1].body).toEqual({ team: "ledger team", tier: 1, dependsOn: ["checkout-api"] });
  await waitFor(() => expect(screen.getByLabelText("Team")).toHaveValue("ledger team"));
});

it("shows a service to people who cannot change it", async () => {
  signIn("responder");
  backend({ "GET /services": [services], "GET /service-map": [{ services: [...graph.services, { name: "mail", team: null, tier: null }], calls: [...graph.calls, { from: "ledger", to: "mail" }] }], "GET /services/ledger/impact": [{ impact: [] }], "GET /services/payments-api/impact": [{ impact: [] }], "GET /incidents": [page([]), page([line()])] });
  await open("services/ledger", "Which service calls which");
  expect(await screen.findByText("Team money, tier 2. Calls nobody.")).toBeVisible();
  expect(screen.getByText("Not registered")).toBeVisible();
  expect(screen.getByText(/As its last deployment said/)).toBeVisible();
  expect(await screen.findByText("No other service depends on it.")).toBeVisible();
  act(() => { window.location.hash = "#/services/payments-api"; });
  expect(await screen.findByText(/Changed by ada/)).toBeVisible();
  expect(await screen.findByRole("link", { name: "1 open incident" })).toBeVisible();
});

it("searches the runbooks and saves a new one", async () => {
  const section = { id: "RB-01#1", title: "Roll back", text: "Return to the version before.", similarity: 0.81 };
  const api = backend({ "GET /runbooks": [{ sections: [section, { ...section, id: "RB-01#2", title: "Afterwards" }] }, { sections: [] }], "PUT /runbooks/RB-20": [refuse(502), {}] });
  await open("runbooks", "What to do when");
  expect(await screen.findByText("Return to the version before.", { selector: "details[open] p" })).toBeVisible();
  await userEvent.type(screen.getByLabelText("What is happening"), "disk is full");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("No runbook fits.")).toBeVisible();
  expect(api.of("GET /runbooks")[1].query.get("text")).toBe("disk is full");
  const save = screen.getByRole("button", { name: "Save" });
  await userEvent.type(screen.getByLabelText("Short name"), "RB-20");
  await userEvent.type(screen.getByLabelText("Title"), "The disk is full");
  await userEvent.type(screen.getByLabelText("Heading"), "How to tell");
  await userEvent.type(screen.getByLabelText("Text"), "Writes fail at once.");
  await userEvent.click(screen.getByRole("button", { name: "Add a part" }));
  expect(save).toBeDisabled();
  const second = within(screen.getByRole("group", { name: "Part 2" }));
  await userEvent.type(second.getByLabelText("Heading"), "Repair");
  await userEvent.type(second.getByLabelText("Text"), "Delete old files.");
  await userEvent.click(save);
  expect(await screen.findByText("The service answered 502")).toBeVisible();
  await userEvent.click(save);
  expect(await screen.findByText(/RB-20 is saved/)).toBeVisible();
  expect(api.of("PUT /runbooks/RB-20")[1].body).toEqual({ title: "The disk is full", sections: [{ title: "How to tell", text: "Writes fail at once." }, { title: "Repair", text: "Delete old files." }] });
  expect(screen.queryByRole("group", { name: "Part 2" })).toBeNull();
});

it("lets only a platform admin write runbooks", async () => {
  signIn();
  backend({ "GET /runbooks": [{ sections: [] }] });
  await open("runbooks", "What to do when");
  expect(await screen.findByText("A platform admin can write runbooks.")).toBeVisible();
});

it("shows the audit trail only to auditors and falls back to the first page", async () => {
  signIn();
  backend({ "GET /overview": [overview()], "GET /incidents": [page([])] });
  await open("audit", "Incident intelligence");
  expect(screen.queryByRole("link", { name: "Audit trail" })).toBeNull();
  expect(screen.getByText("Viewer")).toBeVisible();
});

const files = () => {
  const saved = vi.fn();
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved(this.download); });
  return saved;
};
const entry = (seq: number, changes = {}) => ({ seq, at: after(seq), actor: "ravi", action: "change.approved", subject: "CHG-1", details: JSON.stringify({ action: "ROLLBACK", count: 5 }), hash: "h", ...changes });

it("reads, checks and takes away the audit trail", async () => {
  const saved = files();
  const api = backend({
    "GET /audit": [({ query }: { query: URLSearchParams }) => (query.get("subject") ? [] : query.get("before") ? [entry(1, { details: { note: "x" } })] : [entry(60), entry(11)])],
    "GET /audit/archive": [[{ fromSeq: 1, toSeq: 50, objectKey: "northwind/50.ndjson", sha256: "0123456789abcdef99", archivedAt: after(0) }]],
    "GET /audit/check": [{ intact: true, entries: 60, brokenAt: null }, { intact: false, entries: 60, brokenAt: 7 }, refuse(503)],
    "GET /audit/export": [new Response("{}")],
  });
  await open("audit", "Who did what, and when");
  expect(await screen.findAllByText("Action: ROLLBACK, Count: 5")).toHaveLength(2);
  expect(await screen.findByText("northwind/50.ndjson")).toBeVisible();
  const check = screen.getByRole("button", { name: "Check the chain" });
  await userEvent.click(check);
  expect(await screen.findByText("All 60 entries are as they were written.")).toBeVisible();
  await userEvent.click(check);
  expect(await screen.findByText(/The chain breaks at entry 7/)).toBeVisible();
  await userEvent.click(check);
  expect(await screen.findByText("The service answered 503")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Older" }));
  expect(await screen.findByText("Note: x")).toBeVisible();
  expect(api.of("GET /audit").at(-1)!.query.get("before")).toBe("11");
  expect(screen.getByRole("button", { name: "Older" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Newest" }));
  await screen.findAllByText("Action: ROLLBACK, Count: 5");
  await userEvent.click(screen.getByRole("button", { name: "Download all" }));
  await waitFor(() => expect(saved).toHaveBeenCalledWith("audit.ndjson"));
  fireEvent.change(screen.getByLabelText("Incident, change or service"), { target: { value: " INC-1 " } });
  expect(await screen.findByText("There is no entry.")).toBeVisible();
});

it("shows an empty archive and the reliability report with its file", async () => {
  const saved = files();
  const api = backend({
    "GET /audit": [[entry(1)]],
    "GET /audit/archive": [[]],
    "GET /reports/reliability": [reliability, { services: [], causes: [], changes: [], weeks: [] }],
    "GET /reports/reliability/file": [new Response("service")],
  });
  await open("audit", "Who did what, and when");
  expect(await screen.findByText("Nothing is archived yet.")).toBeVisible();
  act(() => { window.location.hash = "#/reports"; });
  expect(await screen.findByText("3 h 10 min")).toBeVisible();
  expect(screen.getByText("Bad deploy")).toBeVisible();
  expect(screen.getByText("3 (75%)")).toBeVisible();
  expect(screen.getByText("14 Dec 2026")).toBeVisible();
  const first = screen.getByLabelText("First day");
  fireEvent.change(first, { target: { value: "2020-01-01" } });
  expect(await screen.findByText("No change ended in this time.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Download as CSV" }));
  await waitFor(() => expect(saved).toHaveBeenCalledWith(expect.stringMatching(/^reliability-2020-01-01-/)));
  const asked = api.calls.length;
  fireEvent.change(screen.getByLabelText("Last day"), { target: { value: "2019-01-01" } });
  expect(await screen.findByText("The first day has to come before the last one.")).toBeVisible();
  expect(api.calls).toHaveLength(asked);
});

it("signs out, and keeps the last answer when the next one fails", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  auth.tokenParsed = undefined;
  backend({ "GET /overview": [overview(), new Error("offline"), refuse(429)], "GET /incidents": [page([])] });
  await open("", "Incident intelligence");
  expect(await screen.findByText("Signed in")).toBeVisible();
  await screen.findByRole("region", { name: "Incident numbers" });
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(screen.getByRole("alert")).toHaveTextContent("What you see is the last answer.");
  await act(() => vi.advanceTimersByTimeAsync(30_000));
  expect(screen.getByRole("alert")).toHaveTextContent("Too many requests");
  await act(async () => screen.getByRole("button", { name: "Sign out" }).click());
  expect(auth.logout).toHaveBeenCalled();
});

it("shows every signal in the unit that people expect", () => {
  const shown = { error_rate: 0.123, latency_p95_ms: 1234, request_rate: 12.34, cpu: 0.5, memory: 0.5, pool_usage: 1, queue_lag: 5000, restarts: 2, replicas: 3, other_thing: 1.234 };
  expect(Object.entries(shown).map(([name, value]) => signal(name).show(value))).toEqual(["12.3%", "1,234 ms", "12.3", "50%", "50%", "100%", "5,000", "2", "3", "1.23"]);
  expect(signal("other_thing").name).toBe("Other thing");
});
