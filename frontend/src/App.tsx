// Author: Animesh Kumar Dubey
import { useEffect, useState, type ReactNode } from "react";
import { AgentRuns } from "./AgentRuns";
import { has, keycloak } from "./api";
import { Approvals } from "./Changes";
import { Evidence } from "./Evidence";
import { words } from "./format";
import { Incidents } from "./Incidents";
import { IncidentView } from "./IncidentView";
import { Overview } from "./Overview";
import { Audit, Reports } from "./Records";
import { Runbooks } from "./Runbooks";
import { Services } from "./Services";

type Page = { path: string; name: string; sign: string; title: string; show: (id?: string) => ReactNode; only?: string };

const PAGES: Page[] = [
  { path: "", name: "Overview", sign: "▦", title: "Incident intelligence", show: () => <Overview /> },
  { path: "incidents", name: "Incidents", sign: "⌁", title: "What is going wrong", show: (id) => (id ? <IncidentView key={id} id={id} /> : <Incidents />) },
  { path: "evidence", name: "Evidence", sign: "◉", title: "What the services say", show: (id) => <Evidence key={id} service={id} /> },
  { path: "approvals", name: "Approvals", sign: "✓", title: "Changes that wait for a second person", show: () => <Approvals /> },
  { path: "agents", name: "Agent runs", sign: "✳", title: "What the agents found out", show: () => <AgentRuns /> },
  { path: "services", name: "Services", sign: "⛁", title: "Which service calls which", show: (id) => <Services chosen={id} /> },
  { path: "runbooks", name: "Runbooks", sign: "▤", title: "What to do when", show: () => <Runbooks /> },
  { path: "reports", name: "Reports", sign: "◫", title: "How reliable the services were", show: () => <Reports /> },
  { path: "audit", name: "Audit trail", sign: "⛓", title: "Who did what, and when", show: () => <Audit />, only: "auditor" },
];
const PEOPLE = ["responder", "approver", "platform-admin", "auditor"];

const place = () => window.location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);

export function App() {
  const [[path, id], setPlace] = useState(place);
  useEffect(() => {
    const moved = () => {
      setPlace(place());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", moved);
    return () => window.removeEventListener("hashchange", moved);
  }, []);

  const pages = PAGES.filter((page) => !page.only || has(page.only));
  const page = pages.find((candidate) => candidate.path === path) ?? pages[0];
  const who = String(keycloak.tokenParsed?.preferred_username ?? "Signed in");
  const company = words(String(keycloak.tokenParsed?.tenant ?? ""));
  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Pages">
        <a className="brand" href="#/"><span className="brand-mark" aria-hidden="true">OP</span><span>OPS<br />PILOT</span></a>
        <div className="nav-label">{company.toUpperCase()}</div>
        {pages.map((p) => (
          <a key={p.path} className={p === page ? "nav-item active" : "nav-item"} href={`#/${p.path}`} aria-current={p === page ? "page" : undefined} title={p.name}>
            <i aria-hidden="true">{p.sign}</i><span>{p.name}</span>
          </a>
        ))}
        <div className="sidebar-footer">Made-up services in a sandbox.<br />Nothing real is changed.</div>
      </nav>
      <main className="main-content">
        <header className="topbar">
          <div><div className="eyebrow">ON CALL</div><h1>{page.path === "incidents" && id ? "One incident" : page.title}</h1></div>
          <div className="user-chip">
            <span className="avatar" aria-hidden="true">{who.slice(0, 2).toUpperCase()}</span>
            <span>{who}<small>{PEOPLE.filter((role) => has(role)).map(words).join(", ") || "Viewer"}</small></span>
            <button type="button" className="plain" onClick={() => void keycloak.logout()}>Sign out</button>
          </div>
        </header>
        {page.show(id)}
      </main>
    </div>
  );
}
