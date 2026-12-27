// Author: Animesh Kumar Dubey
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { Change, IncidentDetail } from "./api";
import { after, backend, change, detail, proposal, refuse, result, run, services, signIn, soon } from "./test-backend";

vi.mock("keycloak-js", async () => ({ default: (await import("./test-backend")).FakeKeycloak }));

import { App } from "./App";

const open = async (path: string, title: string) => {
  window.location.hash = `#/${path}`;
  render(<App />);
  await screen.findByRole("heading", { name: title, level: 1 });
};
beforeEach(() => signIn("responder", "approver", "platform-admin", "auditor"));

const show = async (answers: (IncidentDetail | Response)[], more: Record<string, unknown[]> = {}) => {
  const api = backend({ "GET /incidents/i-1": answers, "GET /services": [services], ...more });
  await open("incidents/i-1", "One incident");
  await screen.findByRole("region", { name: "History" });
  return api;
};

it("tells the story of an incident with its evidence", async () => {
  const jump = vi.fn();
  Element.prototype.scrollIntoView = jump;
  await show([detail({}, { investigations: [run({ result: result({ similarIncidents: [{ id: "INC-7", title: "Payments failed", text: "Rolled back.", similarity: 0.7 }] }) }), run({ runId: "r-0", status: "FAILED", result: null, startedAt: after(-60) })] })]);
  expect(screen.getByText("A deployment broke payments.")).toBeVisible();
  expect(screen.getByText("91% sure")).toBeVisible();
  expect(screen.getByText("Return payments-api to the version before.")).toBeVisible();
  expect(screen.getByText("No, complete.")).toBeVisible();
  expect(screen.getByText("Payments failed")).toBeVisible();
  expect(screen.getByText("Could not finish")).toBeInTheDocument();
  expect(screen.getByText("Over")).toBeVisible();
  await userEvent.click(screen.getAllByRole("link", { name: "E1" })[0]);
  expect(jump).toHaveBeenCalled();
  expect(window.location.hash).toBe("#/incidents/i-1");
});

it("works before the agents are done and without them", async () => {
  await show([detail({ status: "INVESTIGATING", rootCause: null, rootService: null }, { investigations: [run({ status: "RUNNING", steps: [], result: null, finishedAt: null })] })]);
  expect(screen.getByText("The first agent has just begun.")).toBeVisible();
  expect(screen.getAllByText("Not known yet")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Investigate again" })).toBeNull();
});

it("says that the agents wait for the first signs", async () => {
  await show([detail({ status: "INVESTIGATING" }, { investigations: [] })]);
  expect(screen.getByText(/The agents start in a moment/)).toBeVisible();
});

it("takes over, changes the severity, writes a note and asks the agents again", async () => {
  const item = detail({ status: "NEEDS_PERSON" }, { investigations: [] });
  const api = await show([item, detail({ assignee: "ravi" }, { investigations: [run({ status: "NEEDS_PERSON", reason: "Not sure enough yet", result: result({ proposal: null }) })] })], {
    "POST /incidents/i-1/assignment": [new Response(null, { status: 204 })],
    "POST /incidents/i-1/severity": [refuse(409, { detail: "It is closed" })],
    "POST /incidents/i-1/notes": [{}],
    "POST /incidents/i-1/investigations": [{}],
  });
  expect(screen.getByText("Nobody has asked the agents yet.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "I take it" }));
  expect(await screen.findByText("Not sure enough yet")).toBeVisible();
  expect(screen.getByText("ravi", { selector: "dd" })).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText("Severity"), "SEV2");
  expect(await screen.findByText("It is closed")).toBeVisible();
  expect(api.of("POST /incidents/i-1/severity")[0].body).toEqual({ severity: "SEV2" });
  await userEvent.type(screen.getByLabelText("Write something down"), " Called the team ");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  await waitFor(() => expect(api.of("POST /incidents/i-1/notes")[0]?.body).toEqual({ text: "Called the team" }));
  await waitFor(() => expect(screen.getByLabelText("Write something down")).toHaveValue(""));
  await userEvent.click(screen.getByRole("button", { name: "Investigate again" }));
  await waitFor(() => expect(api.of("POST /incidents/i-1/investigations")).toHaveLength(1));
});

it("closes an incident with what others should know", async () => {
  const api = await show([detail({ status: "MONITORING", rootCause: null }, { quietSince: soon(-4) }), detail({ status: "CLOSED", outcome: "RECOVERED", closedAt: after(30) }, { closedBy: "ravi", note: "It went away." })], { "POST /incidents/i-1/closing": [new Response(null, { status: 204 })] });
  expect(screen.getByText(/Quiet for 4 min/)).toBeVisible();
  await userEvent.click(screen.getByText("Close this incident"));
  const close = screen.getByRole("button", { name: "Close" });
  expect(close).toBeDisabled();
  await userEvent.selectOptions(screen.getByLabelText("How did it end"), "RECOVERED");
  expect(screen.getByLabelText("Cause")).toHaveDisplayValue("Nobody has said");
  await userEvent.type(screen.getByLabelText("What should others know"), "It went away.");
  await userEvent.click(close);
  expect(await screen.findByText("Closed, recovered")).toBeVisible();
  expect(api.of("POST /incidents/i-1/closing")[0].body).toEqual({ outcome: "RECOVERED", rootCause: null, note: "It went away." });
  expect(screen.queryByText("Close this incident")).toBeNull();
  expect(screen.getByText("It went away.")).toBeVisible();
  expect(screen.getByText("Nobody asked for a change.")).toBeVisible();
});

it("offers only the causes that the API takes", async () => {
  const api = await show([detail()], { "POST /incidents/i-1/closing": [{}] });
  await userEvent.click(screen.getByText("Close this incident"));
  expect(screen.getByLabelText("Cause")).toHaveValue("BAD_DEPLOY");
  expect([...screen.getByLabelText<HTMLSelectElement>("Cause").options].map((option) => option.value)).toEqual(["BAD_DEPLOY", "BAD_CONFIG", "MEMORY_LEAK", "TRAFFIC_SPIKE", "CONSUMER_LAG", "DEPENDENCY_DOWN", "UNKNOWN"]);
  await userEvent.selectOptions(screen.getByLabelText("Cause"), "Bad config");
  await userEvent.type(screen.getByLabelText("What should others know"), "The pool was too small.");
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(api.of("POST /incidents/i-1/closing")[0]?.body).toMatchObject({ outcome: "FIXED", rootCause: "BAD_CONFIG" }));
});

it("asks for exactly what the agents advise", async () => {
  const api = await show([detail(), detail({ status: "CHANGING" }, { changes: [change({ own: true })] })], { "POST /incidents/i-1/changes": [refuse(422, { detail: "The policy says no" }), {}] });
  const send = screen.getByRole("button", { name: "Try it in the sandbox" });
  await userEvent.click(send);
  expect(await screen.findByText("The policy says no")).toBeVisible();
  await userEvent.click(send);
  expect(await screen.findByText(/somebody else has to approve it/)).toBeVisible();
  expect(api.of("POST /incidents/i-1/changes")[1].body).toEqual({ action: "ROLLBACK", service: "payments-api", parameters: {}, risk: "LOW", reason: proposal.reason });
  expect(screen.queryByRole("button", { name: "Try it in the sandbox" })).toBeNull();
});

it("asks for something else than the advice", async () => {
  const api = await show([detail({ rootService: null }, { investigations: [run({ result: null, status: "FAILED" })], changes: [change({ status: "UNDONE", finishedAt: after(9) })] })], { "POST /incidents/i-1/changes": [{}] });
  expect(screen.getByLabelText("Service")).toHaveValue("checkout-api");
  await userEvent.selectOptions(screen.getByLabelText("What"), "SCALE");
  await userEvent.type(screen.getByLabelText("Why"), "More people than usual");
  fireEvent.change(screen.getByLabelText("Replicas"), { target: { value: "6" } });
  await screen.findByRole("option", { name: "ledger" });
  await userEvent.selectOptions(screen.getByLabelText("Service"), "ledger");
  await userEvent.selectOptions(screen.getByLabelText("Risk"), "HIGH");
  await userEvent.click(screen.getByRole("button", { name: "Try it in the sandbox" }));
  await waitFor(() => expect(api.of("POST /incidents/i-1/changes")[0]?.body).toEqual({ action: "SCALE", service: "ledger", parameters: { replicas: 6 }, risk: "HIGH", reason: "More people than usual" }));
  await userEvent.selectOptions(screen.getByLabelText("What"), "SET_CONFIG");
  await userEvent.selectOptions(screen.getByLabelText("Setting"), "RETRY_LIMIT");
  fireEvent.change(screen.getByLabelText("New value"), { target: { value: "2" } });
  await userEvent.click(screen.getByRole("button", { name: "Try it in the sandbox" }));
  await waitFor(() => expect(api.of("POST /incidents/i-1/changes")[1]?.body).toMatchObject({ action: "SET_CONFIG", parameters: { name: "RETRY_LIMIT", value: 2 } }));
});

it("only shows an incident to a viewer", async () => {
  signIn();
  await show([detail({}, { changes: [change()] })]);
  expect(screen.getByText("An approver has to look at it.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "I take it" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Add" })).toBeNull();
});

it("lets a second person approve or reject a change", async () => {
  const two = change({ approvalsNeeded: 3, approvals: [] });
  const api = backend({ "GET /changes": [[two], [change({ approvalsNeeded: 2, approvals: [{ person: "ravi", approved: true, note: "Looks right", at: after(3) }] })], []], "POST /changes/c-1/approvals": [refuse(403, { detail: "You are not in this team" }), {}, {}] });
  await open("approvals", "Changes that wait for a second person");
  expect(await screen.findByText("3 more people have to approve it.")).toBeVisible();
  expect(screen.getByRole("link", { name: "Open the incident" })).toHaveAttribute("href", "#/incidents/i-1");
  expect(screen.getByRole("row", { name: "Failing requests 18% 1% 5%" })).toBeVisible();
  expect(screen.getByText("Also felt by checkout-api.")).toBeVisible();
  await userEvent.type(screen.getByLabelText("Note"), "Looks right");
  await userEvent.click(screen.getByRole("button", { name: "Approve and run it" }));
  expect(await screen.findByText("You are not in this team")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Approve and run it" }));
  expect(await screen.findByText(/: Looks right/)).toBeVisible();
  expect(screen.getByText("One more person has to approve it.")).toBeVisible();
  expect(api.of("POST /changes/c-1/approvals")[1].body).toEqual({ decision: "APPROVE", note: "Looks right" });
  await userEvent.click(screen.getByRole("button", { name: "Reject it" }));
  expect(await screen.findByText("No change waits for you.")).toBeVisible();
  expect(api.of("POST /changes/c-1/approvals")[2].body).toEqual({ decision: "REJECT", note: null });
});

it("takes an own request back and shows how earlier changes went", async () => {
  const done: Partial<Change>[] = [
    { status: "VERIFIED", byAgents: false, health: { healthy: true, signals: [{ name: "error_rate", value: 0.01, limit: 0.05, ok: true }] } },
    { status: "UNDONE", action: "SCALE", parameters: { replicas: 6 }, detail: "The signals did not get better", health: { healthy: false, signals: [] } },
    { status: "REJECTED", action: "RESTART", simulation: { helps: false, lookAheadSeconds: 300, affected: [], warnings: [], signals: [] }, approvals: [{ person: "ada", approved: false, note: null, at: after(4) }] },
    { status: "DENIED", action: "SET_CONFIG", parameters: { name: "DB_POOL_SIZE", value: 40 }, simulation: null },
  ];
  const api = backend({
    "GET /changes": [({ query }: { query: URLSearchParams }) => (query.get("waiting") === "true" ? [change({ own: true })] : done.map((one, i) => change({ id: `d-${i}`, number: `CHG-${i + 2}`, ...one })))],
    "POST /changes/c-1/approvals": [{}],
  });
  await open("approvals", "Changes that wait for a second person");
  await userEvent.click(await screen.findByRole("button", { name: "Take it back" }));
  await waitFor(() => expect(api.of("POST /changes/c-1/approvals")[0]?.body).toEqual({ decision: "REJECT", note: null }));
  await userEvent.click(screen.getByRole("button", { name: "All of the last days" }));
  expect(await screen.findByText("Run payments-api with 6 replicas")).toBeVisible();
  expect(screen.getByText("Restart payments-api")).toBeVisible();
  expect(screen.getByText("Set DB_POOL_SIZE of payments-api to 40")).toBeVisible();
  expect(screen.getByText("The signals did not get better")).toBeVisible();
  expect(screen.getByText("Afterwards the service was well")).toBeVisible();
  expect(within(screen.getByRole("table", { name: "Signals of CHG-2 afterwards", hidden: true })).getAllByRole("columnheader", { hidden: true }).map((head) => head.textContent)).toEqual(["Signal", "Afterwards", "Limit"]);
  expect(screen.getByText("Afterwards the service was not well")).toBeVisible();
  expect(screen.getByText("ada said no")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Wait for an approval" }));
  expect(await screen.findByRole("button", { name: "Take it back" })).toBeVisible();
});

it("says when nobody asked for a change yet", async () => {
  backend({ "GET /changes": [[]] });
  await open("approvals", "Changes that wait for a second person");
  await userEvent.click(await screen.findByRole("button", { name: "All of the last days" }));
  expect(await screen.findByText("Nobody asked for a change yet.")).toBeVisible();
});

it("reports a missing incident", async () => {
  backend({ "GET /incidents/i-1": [refuse(404, { detail: "There is no such incident" })] });
  await open("incidents/i-1", "One incident");
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such incident");
});
