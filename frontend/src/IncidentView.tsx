// Author: Animesh Kumar Dubey
import { useState } from "react";
import { has, post, type IncidentDetail, type Outcome, type Result, type Run, type Severity as Level } from "./api";
import { ChangeCard, ChangeForm, asked } from "./Changes";
import { percent, since, time, words } from "./format";
import { useAction, useLive } from "./live";
import { Facts, IncidentState, Loaded, Panel, Refusal, RunState, Severity } from "./parts";

type Reload = () => Promise<void>;

export function IncidentView({ id }: { id: string }) {
  const live = useLive<IncidentDetail>(`/incidents/${encodeURIComponent(id)}`, 3);
  return (
    <>
      <a className="text-link back" href="#/incidents">Back to all incidents</a>
      <Loaded from={live}>
        {(item) => (
          <div className="content-grid">
            <div className="stack">
              <About item={item} reload={live.reload} />
              <Investigation item={item} reload={live.reload} />
            </div>
            <div className="stack">
              <Changing item={item} reload={live.reload} />
              <Alerts item={item} />
              <History item={item} reload={live.reload} />
            </div>
          </div>
        )}
      </Loaded>
    </>
  );
}

function About({ item, reload }: { item: IncidentDetail; reload: Reload }) {
  const { incident } = item;
  const { busy, error, run } = useAction();
  const send = (path: string, body?: unknown) => run(async () => { await post(`/incidents/${incident.id}/${path}`, body); await reload(); });
  const mine = has("responder") && incident.status !== "CLOSED";
  const facts = [
    ["Service", <a key="s" href={`#/evidence/${incident.service}`}>{incident.service}</a>],
    ["Starts in", incident.rootService ?? "Not known yet"],
    ["Cause", incident.rootCause ? words(incident.rootCause) : "Not known yet"],
    ["Works on it", incident.assignee ?? "Nobody yet"],
    ["Began", `${time(incident.openedAt)}${incident.closedAt ? "" : `, ${since(incident.openedAt)} ago`}`],
    ...(incident.closedAt ? [["Closed", `${time(incident.closedAt)} by ${item.closedBy}`]] : []),
  ] as const;
  return (
    <Panel kicker={incident.number} title={incident.title} side={<span className="actions"><Severity of={incident.severity} /><IncidentState of={incident} /></span>}>
      <Refusal text={error} />
      <dl className="facts">{facts.map(([name, value]) => <div key={String(name)}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      {item.note && <blockquote><p>{item.note}</p></blockquote>}
      {incident.status === "MONITORING" && item.quietSince && <p className="quiet">Quiet for {since(item.quietSince)}. It closes by itself when it stays quiet.</p>}
      {mine && (
        <div className="filters">
          <button type="button" className="plain" disabled={busy} onClick={() => send("assignment")}>I take it</button>
          <label>Severity
            <select value={incident.severity} disabled={busy} onChange={(event) => void send("severity", { severity: event.target.value as Level })}>
              {(["SEV1", "SEV2", "SEV3", "SEV4"] as const).map((level) => <option key={level} value={level}>{level.replace("SEV", "SEV ")}</option>)}
            </select>
          </label>
        </div>
      )}
      {mine && <Closing id={incident.id} cause={incident.rootCause} reload={reload} />}
    </Panel>
  );
}

const OUTCOMES: [Outcome, string][] = [
  ["FIXED", "It is fixed"],
  ["RECOVERED", "It went away by itself"],
  ["FALSE_ALARM", "It was a false alarm"],
  ["DUPLICATE", "It belongs to another incident"],
];

/** The causes that the API takes. */
const CAUSES = ["BAD_DEPLOY", "BAD_CONFIG", "MEMORY_LEAK", "TRAFFIC_SPIKE", "CONSUMER_LAG", "DEPENDENCY_DOWN", "UNKNOWN"];

function Closing({ id, cause, reload }: { id: string; cause: string | null; reload: Reload }) {
  const [outcome, setOutcome] = useState<Outcome>("FIXED");
  const [rootCause, setRootCause] = useState(cause ?? "");
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  return (
    <details>
      <summary>Close this incident</summary>
      <form onSubmit={(event) => { event.preventDefault(); void run(async () => { await post(`/incidents/${id}/closing`, { outcome, rootCause: rootCause || null, note: note.trim() }); await reload(); }); }}>
        <Refusal text={error} />
        <label>How did it end<select value={outcome} onChange={(event) => setOutcome(event.target.value as Outcome)}>{OUTCOMES.map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
        <label>Cause<select value={rootCause} onChange={(event) => setRootCause(event.target.value)}>{[...(cause ? [] : [""]), ...CAUSES].map((code) => <option key={code} value={code}>{code ? words(code) : "Nobody has said"}</option>)}</select></label>
        <label>What should others know<textarea value={note} maxLength={2000} rows={3} onChange={(event) => setNote(event.target.value)} /></label>
        <button type="submit" disabled={busy || note.trim().length < 10}>Close</button>
      </form>
    </details>
  );
}

function Investigation({ item, reload }: { item: IncidentDetail; reload: Reload }) {
  const { busy, error, run } = useAction();
  const latest = item.investigations[0];
  const again = has("responder") && item.incident.status !== "CLOSED" && item.incident.status !== "INVESTIGATING" && (
    <button type="button" className="plain" disabled={busy} onClick={() => run(async () => { await post(`/incidents/${item.incident.id}/investigations`); await reload(); })}>
      Investigate again
    </button>
  );
  return (
    <Panel kicker="ADVICE, NOT A DECISION" title="Investigation" side={again}>
      <Refusal text={error} />
      {latest ? <RunText run={latest} /> : <p className="quiet">{item.incident.status === "INVESTIGATING" ? "The agents start in a moment, once the first signs are together." : "Nobody has asked the agents yet."}</p>}
      {item.investigations.length > 1 && (
        <details>
          <summary>Earlier investigations</summary>
          {item.investigations.slice(1).map((old) => <p key={old.runId}>{time(old.startedAt)}, {old.requestedBy}: <RunState of={old.status} /> {old.result?.rootCauseTitle}</p>)}
        </details>
      )}
    </Panel>
  );
}

function RunText({ run }: { run: Run }) {
  return (
    <>
      <p><RunState of={run.status} /> <span className="quiet">Asked for by {run.requestedBy}, {time(run.startedAt)}</span></p>
      {run.reason && <p className="notice warn">{run.reason}</p>}
      {run.result && <Found result={run.result} />}
      <h3>Step by step</h3>
      {run.steps.length === 0 && <p className="quiet">The first agent has just begun.</p>}
      <ul className="agents">
        {run.steps.map((step) => (
          <li key={step.at + step.agent}><span><b>{step.agent}</b><br /><small>{time(step.at)}</small></span><p>{step.summary} <Facts ids={step.evidence} /></p></li>
        ))}
      </ul>
      {run.result && (
        <details open>
          <summary>All evidence</summary>
          <ul className="evidence">{run.result.evidence.map((fact) => <li key={fact.id} id={fact.id}><b>{fact.id}</b> {fact.service}: {fact.text}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function Found({ result }: { result: Result }) {
  return (
    <>
      <p className="advice"><b>{result.rootCauseTitle}</b> in {result.rootService}</p>
      <span className="quiet">{percent(result.confidence)} sure</span>
      <div className="sure" aria-hidden="true"><i style={{ width: percent(result.confidence) }} /></div>
      <p>{result.story}</p>
      <h3>What it could be</h3>
      <ol className="steps">
        {result.hypotheses.map((one) => <li key={one.cause}><b>{one.title}</b>, {percent(one.confidence)}. {one.explanation} <Facts ids={one.evidence} /></li>)}
      </ol>
      {result.proposal && (
        <>
          <h3>What the agents advise</h3>
          <p><b>{asked(result.proposal)}.</b> {result.proposal.reason} {result.proposal.expected} <Facts ids={result.proposal.evidence} /></p>
        </>
      )}
      <h3>How far the advice can be trusted</h3>
      <ul className="checks">
        {result.checks.map((check) => <li key={check.name} className={check.passed ? "yes" : "no"}><b>{check.passed ? "Yes" : "No"}, {check.name}.</b> {check.detail}</li>)}
      </ul>
      {[["From the runbooks", result.runbooks] as const, ["Similar incidents", result.similarIncidents] as const].map(([title, list]) => list.length > 0 && (
        <div key={title}>
          <h3>{title}</h3>
          {list.map((passage) => <details key={passage.id}><summary>{passage.title}</summary><p>{passage.text}</p></details>)}
        </div>
      ))}
    </>
  );
}

function Changing({ item, reload }: { item: IncidentDetail; reload: Reload }) {
  const proposal = item.investigations[0]?.result?.proposal ?? undefined;
  const running = item.changes.some((change) => change.finishedAt === null);
  const open = has("responder") && item.incident.status !== "CLOSED" && !running;
  return (
    <Panel kicker="TRIED, APPROVED, CHECKED" title="Changes">
      {item.changes.length === 0 && !open && <p className="quiet">Nobody asked for a change.</p>}
      {item.changes.map((change) => <ChangeCard key={change.id} change={change} reload={reload} />)}
      {open && <ChangeForm key={proposal ? asked(proposal) : ""} incident={item.incident} proposal={proposal} reload={reload} />}
    </Panel>
  );
}

function Alerts({ item }: { item: IncidentDetail }) {
  return (
    <Panel kicker="WHAT RANG" title="Alerts">
      <ul className="evidence">
        {item.alerts.map((alert) => (
          <li key={alert.id}>
            <b>{alert.name}</b> on {alert.service}, {alert.severity.toLowerCase()} <span className={`status ${alert.status === "FIRING" ? "review" : "approved"}`}>{alert.status === "FIRING" ? "Still on" : "Over"}</span>
            <br />{alert.summary}<br />
            <small className="quiet">{time(alert.startedAt)}, from {alert.source}</small>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function History({ item, reload }: { item: IncidentDetail; reload: Reload }) {
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  return (
    <Panel kicker="WHAT HAPPENED" title="History">
      <Refusal text={error} />
      {has("responder") && (
        <form onSubmit={(event) => { event.preventDefault(); void run(async () => { await post(`/incidents/${item.incident.id}/notes`, { text: text.trim() }); setText(""); await reload(); }); }}>
          <label>Write something down<textarea rows={2} maxLength={2000} value={text} onChange={(event) => setText(event.target.value)} /></label>
          <button type="submit" className="plain" disabled={busy || !text.trim()}>Add</button>
        </form>
      )}
      <ol className="timeline">
        {item.timeline.map((line) => <li key={line.at + line.text}><time dateTime={line.at}>{time(line.at)}</time><b>{line.actor}</b><p>{line.text}</p></li>)}
      </ol>
    </Panel>
  );
}
