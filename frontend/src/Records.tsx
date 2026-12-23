// Author: Animesh Kumar Dubey
import { useState } from "react";
import { download, get, type Archived, type AuditCheck, type AuditEntry, type Reliability } from "./api";
import { count, day, duration, percent, time, words } from "./format";
import { useAction, useLive } from "./live";
import { Loaded, Panel, Refusal } from "./parts";

const details = (entry: AuditEntry) => {
  const values = typeof entry.details === "string" ? (JSON.parse(entry.details) as Record<string, unknown>) : entry.details;
  return Object.entries(values).map(([name, value]) => `${words(name)}: ${typeof value === "string" ? value : JSON.stringify(value)}`).join(", ");
};

export function Audit() {
  const [before, setBefore] = useState<number>();
  const [subject, setSubject] = useState("");
  const [checked, setChecked] = useState<AuditCheck>();
  const query = new URLSearchParams({ ...(subject && { subject }), ...(before !== undefined && { before: String(before) }) });
  const live = useLive<AuditEntry[]>(`/audit?${query}`, 15);
  const archive = useLive<Archived[]>("/audit/archive", 60);
  const { busy, error, run } = useAction();
  return (
    <div className="stack">
      <Panel
        kicker="NOBODY CAN CHANGE IT"
        title="Audit trail"
        side={
          <div className="actions">
            <button type="button" className="plain" disabled={busy} onClick={() => run(async () => setChecked(await get("/audit/check")))}>Check the chain</button>
            <button type="button" className="plain" disabled={busy} onClick={() => run(() => download("/audit/export", "audit.ndjson"))}>Download all</button>
          </div>
        }
      >
        <Refusal text={error} />
        {checked && (
          <div className={`notice ${checked.intact ? "good" : "bad"}`} role="status">
            {checked.intact ? `All ${count(checked.entries)} entries are as they were written.` : `The chain breaks at entry ${checked.brokenAt}. Somebody changed or removed something.`}
          </div>
        )}
        <label className="search">Incident, change or service<input value={subject} placeholder="INC-1001" onChange={(event) => { setSubject(event.target.value.trim()); setBefore(undefined); }} /></label>
        <Loaded from={live}>
          {(entries) => entries.length === 0 ? <p className="quiet">There is no entry.</p> : (
            <>
              <div className="table-wrap">
                <table>
                  <thead><tr><th scope="col">No.</th><th scope="col">When</th><th scope="col">Who</th><th scope="col">What</th><th scope="col">Details</th></tr></thead>
                  <tbody>{entries.map((entry) => <tr key={entry.seq}><td title={entry.hash}>{entry.seq}</td><td>{time(entry.at)}</td><td>{entry.actor}</td><td><b>{words(entry.action)}</b><small>{entry.subject}</small></td><td className="long">{details(entry)}</td></tr>)}</tbody>
                </table>
              </div>
              <div className="pager">
                <button type="button" disabled={before === undefined} onClick={() => setBefore(undefined)}>Newest</button>
                <button type="button" disabled={entries.at(-1)!.seq === 1} onClick={() => setBefore(entries.at(-1)!.seq)}>Older</button>
              </div>
            </>
          )}
        </Loaded>
      </Panel>
      <Panel kicker="LOCKED FILES" title="Archive">
        <Loaded from={archive}>
          {(files) => files.length === 0 ? <p className="quiet">Nothing is archived yet.</p> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th scope="col">Entries</th><th scope="col">File</th><th scope="col">Fingerprint</th><th scope="col">When</th></tr></thead>
                <tbody>{files.map((file) => <tr key={file.toSeq}><td>{file.fromSeq} to {file.toSeq}</td><td>{file.objectKey}</td><td>{file.sha256.slice(0, 16)}</td><td>{time(file.archivedAt)}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </Loaded>
      </Panel>
    </div>
  );
}

const iso = (daysAgo: number) => new Date(Date.now() - daysAgo * 86_400_000).toISOString().slice(0, 10);
const ACTIONS = { ROLLBACK: "Return to the version before", RESTART: "Restart", SCALE: "Change the replicas", SET_CONFIG: "Change a setting" };

export function Reports() {
  const [from, setFrom] = useState(() => iso(29));
  const [to, setTo] = useState(() => iso(0));
  const valid = from !== "" && to !== "" && from <= to;
  const live = useLive<Reliability>(valid ? `/reports/reliability?from=${from}&to=${to}` : null, 60);
  const { busy, error, run } = useAction();
  return (
    <div className="stack">
      <div className="filters">
        <label>First day<input type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></label>
        <label>Last day<input type="date" value={to} onChange={(event) => setTo(event.target.value)} /></label>
        <button type="button" className="plain" disabled={busy || !valid} onClick={() => run(() => download(`/reports/reliability/file?from=${from}&to=${to}`, `reliability-${from}-${to}.csv`))}>Download as CSV</button>
      </div>
      <Refusal text={error} />
      {!valid ? <p className="quiet">The first day has to come before the last one.</p> : (
        <Loaded from={live}>
          {(report) => (
            <>
              <Panel kicker="FROM THE HISTORY OF CLOSED INCIDENTS" title="Services">
                <Rows empty="No incident ended in this time." head={["Service", "Incidents", "Severity 1", "Alerts", "Usual time", "Longest time"]}
                  rows={report.services.map((s) => [s.service, count(s.incidents), count(s.sev1), count(s.alerts), duration(s.medianMinutes), duration(s.longestMinutes)])} />
              </Panel>
              <div className="content-grid">
                <Panel kicker="WHY" title="Causes">
                  <Rows empty="No cause is known." head={["Cause", "Incidents", "Usual time"]} rows={report.causes.map((c) => [words(c.cause), count(c.incidents), duration(c.medianMinutes)])} />
                </Panel>
                <Panel kicker="DID IT HELP" title="Changes">
                  <Rows empty="No change ended in this time." head={["What", "Asked for", "Helped", "Undone", "Advised by agents"]}
                    rows={report.changes.map((c) => [ACTIONS[c.action], count(c.total), `${count(c.worked)} (${percent(c.worked / c.total)})`, count(c.undone), count(c.proposedByAgents)])} />
                </Panel>
              </div>
              <Panel kicker="WEEK BY WEEK" title="Incidents">
                <Rows empty="No incident ended in this time." head={["Week from", "Incidents"]} rows={report.weeks.map((w) => [day(w.week), count(w.incidents)])} />
              </Panel>
            </>
          )}
        </Loaded>
      )}
    </div>
  );
}

function Rows({ head, rows, empty }: { head: string[]; rows: string[][]; empty: string }) {
  if (rows.length === 0) return <p className="quiet">{empty}</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{head.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row[0]}>{row.map((cell, i) => <td key={head[i]}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
