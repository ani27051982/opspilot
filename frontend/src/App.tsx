// Author: Animesh Kumar Dubey
import { useState } from "react";

type Incident = { id: string; title: string; service: string; severity: string; age: string; status: string };
const incidents: Incident[] = [
  { id: "INC-2841", title: "Checkout latency elevated", service: "checkout-api", severity: "SEV-1", age: "8 min", status: "Investigating" },
  { id: "INC-2838", title: "Consumer lag above threshold", service: "ledger-stream", severity: "SEV-2", age: "22 min", status: "Mitigating" },
  { id: "INC-2832", title: "Elevated 5xx responses", service: "identity-edge", severity: "SEV-3", age: "1 hr", status: "Monitoring" },
];

export default function App() {
  const [selected, setSelected] = useState(incidents[0]);
  const [simulation, setSimulation] = useState("Not run");
  const [approval, setApproval] = useState("Not requested");

  // This demo requires a successful isolated simulation before showing an approval request.
  // It has no production credentials and cannot execute the proposed change.
  return (
    <main className="ops-shell">
      <aside className="ops-sidebar">
        <a className="ops-brand" href="#home"><span className="ops-logo">O</span><span>OPS<span className="brand-light">PILOT</span><small>INCIDENT INTELLIGENCE</small></span></a>
        <div className="nav-caption">COMMAND CENTER</div>
        <a className="ops-nav selected" href="#home">▦ <span>Overview</span></a>
        <a className="ops-nav" href="#incidents">⌁ <span>Incidents</span><b>3</b></a>
        <a className="ops-nav" href="#evidence">◉ <span>Evidence explorer</span></a>
        <a className="ops-nav" href="#approval">✓ <span>Approvals</span></a>
        <a className="ops-nav" href="#agents">✳ <span>Agent runs</span></a>
        <div className="ops-side-bottom"><span className="pulse" /> SANDBOX CONNECTED<br /><small>Production actions disabled</small></div>
      </aside>
      <section className="ops-main" id="home">
        <header className="ops-top"><div><div className="ops-eyebrow">SRE COMMAND / ACTIVE INCIDENTS</div><h1>Incident intelligence</h1><p>Investigate with evidence. Simulate before requesting approval.</p></div><div className="commander"><span className="commander-avatar">IC</span><span>Incident Commander<small>On-call · Demo</small></span><span>⌄</span></div></header>
        <section className="ops-stats"><article><small>ACTIVE INCIDENTS</small><strong>03</strong><span>Across 3 services</span></article><article><small>AGENT INVESTIGATIONS</small><strong>07</strong><span className="mint">● All evidence linked</span></article><article><small>CHANGES AWAITING APPROVAL</small><strong>01</strong><span className="amber">4-eyes review required</span></article><article><small>PRODUCTION EXECUTIONS</small><strong>00</strong><span>Nothing runs automatically</span></article></section>
        <section className="ops-layout">
          <article className="ops-panel incidents-panel" id="incidents"><div className="ops-panel-head"><div><div className="ops-eyebrow">LIVE QUEUE</div><h2>Incidents</h2></div><button className="outline-btn" type="button">All incidents ↗</button></div>
            {incidents.map((item) => <button key={item.id} className={`incident-row ${selected.id === item.id ? "row-active" : ""}`} onClick={() => { setSelected(item); setSimulation("Not run"); setApproval("Not requested"); }} type="button"><span className={`severity ${item.severity.toLowerCase()}`}>{item.severity}</span><span className="incident-copy"><strong>{item.title}</strong><small>{item.id} · {item.service} · {item.age} ago</small></span><span className="row-status">{item.status}</span><span className="row-arrow">›</span></button>)}
          </article>
          <article className="ops-panel agent-panel" id="agents"><div className="ops-panel-head"><div><div className="ops-eyebrow">LANGGRAPH SUPERVISOR · CHECKPOINTED</div><h2>Investigation</h2></div><span className="run-pill"><i /> RUN COMPLETE</span></div><div className="incident-title"><span className="severity sev-1">{selected.severity}</span><div><h3>{selected.title}</h3><small>{selected.id} · {selected.service} · started {selected.age} ago</small></div></div>
            <div className="confidence-box"><div><span className="confidence-number">87%</span><span className="confidence-label">Root-cause confidence</span></div><div className="confidence-bar"><span /></div><small>Evidence-ranked · 4 signals correlated</small></div>
            <div className="timeline" id="evidence"><div className="timeline-step done"><span>✓</span><div><strong>Triage agent</strong><small>Classified as latency regression · SEV-1</small></div><time>12:04:12</time></div><div className="timeline-step done"><span>✓</span><div><strong>Correlation agent</strong><small>Matched deploy v2.18.4 to p95 increase</small></div><time>12:04:18</time></div><div className="timeline-step done"><span>✓</span><div><strong>Hypothesis agent</strong><small>Connection pool exhaustion · 3 traces linked</small></div><time>12:04:23</time></div><div className="timeline-step"><span>4</span><div><strong>Runbook agent</strong><small>Retrieved 2 cited recovery procedures</small></div><time>12:04:29</time></div></div>
            <div className="recommendation"><div className="rec-head"><span>RECOMMENDED CHANGE</span><span className="risk-tag">LOW RISK · REVERSIBLE</span></div><strong>Roll back checkout-api to v2.18.3</strong><p>Expected impact: restore connection pool baseline. Simulation required before approval.</p><div className="source-link">Evidence: <a href="#evidence">deploy event · trace group 9a31 · runbook RB-14</a></div><div className="action-buttons"><button className="simulate-btn" type="button" onClick={() => setSimulation("Passed · no production access")}>Run sandbox simulation</button><button className="approval-btn" id="approval" type="button" onClick={() => setApproval(simulation.startsWith("Passed") ? "Approval requested · awaiting second reviewer" : "Simulation required first")} disabled={approval.startsWith("Approval")}>Request approval</button></div><div className="action-feedback" role="status">Simulation: {simulation} · {approval}</div></div>
          </article>
        </section>
        <footer className="ops-footer"><span>● Synthetic telemetry · isolated sandbox</span><span>Agent suggestions are advisory; production changes require signed human approval.</span></footer>
      </section>
    </main>
  );
}
