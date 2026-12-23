// Author: Animesh Kumar Dubey
import { useState } from "react";
import { has, post, type Action, type Change, type IncidentLine, type Proposal, type Risk, type Service } from "./api";
import { count, left, signal, time, words } from "./format";
import { useAction, useLive } from "./live";
import { ChangeState, Loaded, Panel, Refusal } from "./parts";

const SETTINGS = { DB_POOL_SIZE: "Size of the database pool", RETRY_LIMIT: "How often a failed call is repeated" };

/** What is asked for, as a sentence. */
export function asked({ action, service, parameters }: Pick<Proposal, "action" | "service" | "parameters">): string {
  switch (action) {
    case "ROLLBACK":
      return `Return ${service} to the version before`;
    case "RESTART":
      return `Restart ${service}`;
    case "SCALE":
      return `Run ${service} with ${parameters.replicas} replicas`;
    case "SET_CONFIG":
      return `Set ${parameters.name} of ${service} to ${parameters.value}`;
  }
}

export function Approvals() {
  const [waiting, setWaiting] = useState(true);
  const live = useLive<Change[]>(`/changes?waiting=${waiting}`, 4);
  return (
    <Panel kicker="TWO PEOPLE" title="Changes">
      <div className="tabs" role="group" aria-label="Which changes">
        <button type="button" aria-pressed={waiting} onClick={() => setWaiting(true)}>Wait for an approval</button>
        <button type="button" aria-pressed={!waiting} onClick={() => setWaiting(false)}>All of the last days</button>
      </div>
      <Loaded from={live}>
        {(changes) => changes.length === 0 ? <p className="quiet">{waiting ? "No change waits for you." : "Nobody asked for a change yet."}</p> : (
          <>{changes.map((change) => <ChangeCard key={change.id} change={change} reload={live.reload} linked />)}</>
        )}
      </Loaded>
    </Panel>
  );
}

const share = (name: string, value: number) => signal(name).show(value);

export function ChangeCard({ change, reload, linked = false }: { change: Change; reload: () => Promise<void>; linked?: boolean }) {
  const { simulation, health } = change;
  return (
    <article className="change" aria-label={change.number}>
      <p><b>{change.number}</b> <ChangeState of={change.status} /> {linked && <a className="text-link" href={`#/incidents/${change.incidentId}`}>Open the incident</a>}</p>
      <h3>{asked(change)}</h3>
      <p>{change.reason}</p>
      <p className="quiet">
        Asked for by {change.requester}{change.byAgents && ", as the agents advised"}, {time(change.requestedAt)}. {words(change.risk)} risk.
        {change.status === "WAITING_APPROVAL" && ` ${left(change.expiresAt)}.`}
      </p>
      {change.detail && <p className="notice warn">{change.detail}</p>}
      {simulation && (
        <details open={change.status === "WAITING_APPROVAL"}>
          <summary>{simulation.helps ? "The simulation says that it helps" : "The simulation says that it does not help"}</summary>
          <Signals name={change.number} head={["Signal", "Without it", "With it", "Should stay below"]} rows={simulation.signals.map((s) => [s.name, share(s.name, s.without), share(s.name, s.with), s.limit === null ? "" : share(s.name, s.limit)])} />
          {simulation.affected.length > 0 && <p>Also felt by {simulation.affected.join(", ")}.</p>}
          {simulation.warnings.map((warning) => <p key={warning} className="notice warn">{warning}</p>)}
        </details>
      )}
      {health && (
        <details>
          <summary>{health.healthy ? "Afterwards the service was well" : "Afterwards the service was not well"}</summary>
          <Signals name={`${change.number} afterwards`} head={["Signal", "Afterwards", "Should stay below"]} rows={health.signals.map((s) => [s.name, share(s.name, s.value), share(s.name, s.limit)])} />
        </details>
      )}
      {change.approvals.map((vote) => <p key={vote.at}><b>{vote.person} {vote.approved ? "approved" : "said no"}</b>, {time(vote.at)}{vote.note && `: ${vote.note}`}</p>)}
      {change.status === "WAITING_APPROVAL" && <Answer change={change} reload={reload} />}
    </article>
  );
}

function Signals({ name, head, rows }: { name: string; head: string[]; rows: string[][] }) {
  return (
    <div className="table-wrap">
      <table aria-label={`Signals of ${name}`}>
        <thead><tr>{head.map((title) => <th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{rows.map(([first, ...others]) => <tr key={first}><td>{signal(first).name}</td>{others.map((value, i) => <td key={head[i + 1]}>{value}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function Answer({ change, reload }: { change: Change; reload: () => Promise<void> }) {
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  const answer = (decision: "APPROVE" | "REJECT") =>
    run(async () => {
      await post(`/changes/${change.id}/approvals`, { decision, note: note.trim() || null });
      setNote("");
      await reload();
    });
  const missing = change.approvalsNeeded - change.approvals.length;
  return (
    <>
      <Refusal text={error} />
      <p className="quiet">{missing === 1 ? "One more person has" : `${count(missing)} more people have`} to approve it.</p>
      {change.own ? (
        <>
          <p className="quiet">You asked for this, so somebody else has to approve it.</p>
          <button type="button" className="plain" disabled={busy} onClick={() => answer("REJECT")}>Take it back</button>
        </>
      ) : !has("approver") ? (
        <p className="quiet">An approver has to look at it.</p>
      ) : (
        <>
          <label>Note<input value={note} maxLength={1000} onChange={(event) => setNote(event.target.value)} /></label>
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => answer("APPROVE")}>Approve and run it</button>
            <button type="button" className="plain" disabled={busy} onClick={() => answer("REJECT")}>Reject it</button>
          </div>
        </>
      )}
    </>
  );
}

/** Starts with what the agents advise, and a person can change it. */
export function ChangeForm({ incident, proposal, reload }: { incident: IncidentLine; proposal?: Proposal; reload: () => Promise<void> }) {
  const services = useLive<Service[]>("/services", 60);
  const [wish, setWish] = useState({
    action: proposal?.action ?? ("ROLLBACK" as Action),
    service: proposal?.service ?? incident.rootService ?? incident.service,
    risk: proposal?.risk ?? ("MEDIUM" as Risk),
    reason: proposal?.reason ?? "",
    replicas: String(proposal?.parameters.replicas ?? 3),
    name: String(proposal?.parameters.name ?? "DB_POOL_SIZE"),
    value: String(proposal?.parameters.value ?? 40),
  });
  const { busy, error, run } = useAction();
  const set = (part: Partial<typeof wish>) => setWish({ ...wish, ...part });
  const { action, service, risk } = wish;
  const parameters = action === "SCALE" ? { replicas: Number(wish.replicas) } : action === "SET_CONFIG" ? { name: wish.name, value: Number(wish.value) } : {};
  const names = services.data?.map((one) => one.name) ?? [];
  return (
    <form onSubmit={(event) => { event.preventDefault(); void run(async () => { await post(`/incidents/${incident.id}/changes`, { action, service, parameters, risk, reason: wish.reason.trim() }); await reload(); }); }}>
      <h3>{proposal ? "Ask for what the agents advise, or for something else" : "Ask for a change"}</h3>
      <Refusal text={error} />
      <label>What<select value={action} onChange={(event) => set({ action: event.target.value as Action })}>
        <option value="ROLLBACK">Return to the version before</option>
        <option value="RESTART">Restart</option>
        <option value="SCALE">Change the number of replicas</option>
        <option value="SET_CONFIG">Change a setting</option>
      </select></label>
      <label>Service<select value={service} onChange={(event) => set({ service: event.target.value })}>{[service, ...names.filter((name) => name !== service)].map((name) => <option key={name}>{name}</option>)}</select></label>
      {action === "SCALE" && <label>Replicas<input type="number" min={1} max={20} required value={wish.replicas} onChange={(event) => set({ replicas: event.target.value })} /></label>}
      {action === "SET_CONFIG" && (
        <>
          <label>Setting<select value={wish.name} onChange={(event) => set({ name: event.target.value })}>{Object.entries(SETTINGS).map(([name, text]) => <option key={name} value={name}>{text}</option>)}</select></label>
          <label>New value<input type="number" required value={wish.value} onChange={(event) => set({ value: event.target.value })} /></label>
        </>
      )}
      <label>Risk<select value={risk} onChange={(event) => set({ risk: event.target.value as Risk })}>{["LOW", "MEDIUM", "HIGH"].map((level) => <option key={level} value={level}>{words(level)}</option>)}</select></label>
      <label>Why<textarea rows={3} maxLength={1000} value={wish.reason} onChange={(event) => set({ reason: event.target.value })} /></label>
      <button type="submit" disabled={busy || wish.reason.trim().length < 10}>Try it in the sandbox</button>
      <p className="quiet">If the simulation helps, another person decides whether it runs.</p>
    </form>
  );
}
