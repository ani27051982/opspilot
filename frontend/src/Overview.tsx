// Author: Animesh Kumar Dubey
import { useState } from "react";
import { has, put, type Freeze, type IncidentPage, type Overview as Data } from "./api";
import { Hours } from "./charts";
import { count, duration, percent, time } from "./format";
import { IncidentTable } from "./Incidents";
import { useAction, useLive } from "./live";
import { Loaded, Panel, Refusal } from "./parts";

export function Overview() {
  const overview = useLive<Data>("/overview", 5);
  const queue = useLive<IncidentPage>("/incidents", 5);
  return (
    <>
      <div className="banner">
        <div>
          <span className="banner-kicker">AGENTS ADVISE, PEOPLE DECIDE</span>
          <h2>Evidence first. Then a second person.</h2>
          <p>A change runs only after the policy allows it, a simulation shows that it helps and somebody else approves it. If it does not help, it is undone.</p>
        </div>
        <span className="shield" aria-hidden="true">✓</span>
      </div>
      <Loaded from={overview}>
        {(data) => (
          <>
            {!data.agentsAnswer && <div className="notice warn" role="alert">The agents do not answer. Incidents go to people right away.</div>}
            {!data.sandboxAnswers && <div className="notice warn" role="alert">The sandbox does not answer, so no change can be tried or carried out.</div>}
            {data.freeze.frozen && <div className="notice warn" role="alert">All changes are stopped since {time(data.freeze.changedAt!)}: {data.freeze.reason}</div>}
            <section className="metrics" aria-label="Incident numbers">
              <a className="metric-card teal" href="#/incidents">
                <span className="metric-label">OPEN INCIDENTS</span>
                <strong>{count(data.open)}</strong>
                <span className="metric-foot">{data.serious ? `${count(data.serious)} of severity 1 or 2` : "None of severity 1 or 2"}</span>
              </a>
              <a className="metric-card amber" href="#/incidents">
                <span className="metric-label">NEED A PERSON</span>
                <strong>{count(data.needPerson)}</strong>
                <span className="metric-foot">With an advice, or because the agents were not sure</span>
              </a>
              <a className="metric-card violet" href="#/approvals">
                <span className="metric-label">CHANGES TO APPROVE</span>
                <strong>{count(data.waitForApproval)}</strong>
                <span className="metric-foot">Never by the one who asked</span>
              </a>
              <article className="metric-card blue">
                <span className="metric-label">USUAL TIME TO REPAIR, 30 DAYS</span>
                <strong>{data.medianMinutes === null ? "None yet" : duration(data.medianMinutes)}</strong>
                <span className="metric-foot">
                  {data.changes ? `In 7 days ${percent(data.verified / data.changes)} of ${count(data.changes)} changes helped, ${count(data.undone)} undone` : "No change ran in 7 days"}
                </span>
              </article>
            </section>
            <div className="content-grid">
              <Panel kicker="LAST 24 HOURS" title="Many alerts, few incidents"><Hours hours={data.hours} /></Panel>
              <FreezeSwitch freeze={data.freeze} reload={overview.reload} />
            </div>
          </>
        )}
      </Loaded>
      <Panel kicker="MOST SERIOUS FIRST" title="Open incidents" side={<a className="text-link" href="#/incidents">All incidents</a>}>
        <Loaded from={queue}>{(page) => <IncidentTable incidents={page.incidents.slice(0, 6)} empty="Nothing is wrong right now." />}</Loaded>
      </Panel>
    </>
  );
}

/** Everybody on call may stop all changes at once. Only a platform admin may allow them again. */
function FreezeSwitch({ freeze, reload }: { freeze: Freeze; reload: () => Promise<void> }) {
  const [reason, setReason] = useState("");
  const { busy, error, run } = useAction();
  const may = freeze.frozen ? has("platform-admin") : has("responder", "platform-admin");
  return (
    <Panel kicker="EMERGENCY BRAKE" title={freeze.frozen ? "Changes are stopped" : "Changes are allowed"}>
      <Refusal text={error} />
      {freeze.changedBy && <p>{freeze.changedBy} {freeze.frozen ? "stopped" : "allowed"} them, {time(freeze.changedAt!)}: {freeze.reason}</p>}
      {may ? (
        <form onSubmit={(event) => { event.preventDefault(); void run(async () => { await put("/freeze", { frozen: !freeze.frozen, reason: reason.trim() }); setReason(""); await reload(); }); }}>
          <label>Why<input value={reason} maxLength={500} onChange={(event) => setReason(event.target.value)} placeholder={freeze.frozen ? "What is safe again?" : "What is happening?"} /></label>
          <button type="submit" disabled={busy || reason.trim().length < 5}>{freeze.frozen ? "Allow changes again" : "Stop all changes"}</button>
        </form>
      ) : (
        <p className="quiet">{freeze.frozen ? "A platform admin can allow them again." : "Everybody on call can stop them."}</p>
      )}
    </Panel>
  );
}
