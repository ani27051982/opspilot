// Author: Animesh Kumar Dubey
import { useState } from "react";
import type { IncidentLine, IncidentPage, Service } from "./api";
import { count, since, time } from "./format";
import { useLive } from "./live";
import { IncidentState, Loaded, Panel, Severity } from "./parts";

export function IncidentTable({ incidents, empty }: { incidents: IncidentLine[]; empty: string }) {
  if (incidents.length === 0) return <p className="quiet">{empty}</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{["Incident", "What", "How bad", "Status", "Alerts", "Since"].map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>
          {incidents.map((item) => (
            <tr key={item.id}>
              <td><a className="case-link" href={`#/incidents/${item.id}`}>{item.number}</a><small>{item.service}</small></td>
              <td><b>{item.title}</b>{item.rootService && item.rootService !== item.service && <small>Starts in {item.rootService}</small>}</td>
              <td><Severity of={item.severity} /></td>
              <td><IncidentState of={item} />{item.assignee && <small>With {item.assignee}</small>}</td>
              <td>{count(item.alerts)}<small>{item.firing ? `${count(item.firing)} still on` : "All quiet"}</small></td>
              <td>{item.closedAt ? time(item.openedAt) : since(item.openedAt)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const VIEWS = [
  ["Open", "INVESTIGATING,READY,NEEDS_PERSON,CHANGING,MONITORING"],
  ["Needs a person", "NEEDS_PERSON"],
  ["Advice is ready", "READY"],
  ["Being repaired", "CHANGING,MONITORING"],
  ["Closed", "CLOSED"],
] as const;

export function Incidents() {
  const [chosen, choose] = useState({ view: 0, service: "", page: 0 });
  const query = new URLSearchParams({ status: VIEWS[chosen.view][1], page: String(chosen.page), ...(chosen.service && { service: chosen.service }) });
  const list = useLive<IncidentPage>(`/incidents?${query}`, 5);
  const services = useLive<Service[]>("/services", 60);
  return (
    <Panel kicker="ALERTS THAT BELONG TOGETHER" title="Incidents">
      <div className="tabs" role="group" aria-label="Which incidents">
        {VIEWS.map(([name], index) => (
          <button key={name} type="button" aria-pressed={index === chosen.view} onClick={() => choose({ ...chosen, view: index, page: 0 })}>{name}</button>
        ))}
      </div>
      <label className="search">Service
        <select value={chosen.service} onChange={(event) => choose({ ...chosen, service: event.target.value, page: 0 })}>
          <option value="">All services</option>
          {services.data?.map((service) => <option key={service.name}>{service.name}</option>)}
        </select>
      </label>
      <Loaded from={list}>
        {(data) => (
          <>
            <IncidentTable incidents={data.incidents} empty="There is no such incident." />
            <div className="pager">
              <button type="button" disabled={chosen.page === 0} onClick={() => choose({ ...chosen, page: chosen.page - 1 })}>Back</button>
              <span>Page {data.page + 1} of {Math.max(data.pages, 1)}, {count(data.total)} incidents</span>
              <button type="button" disabled={chosen.page + 1 >= data.pages} onClick={() => choose({ ...chosen, page: chosen.page + 1 })}>Next</button>
            </div>
          </>
        )}
      </Loaded>
    </Panel>
  );
}
