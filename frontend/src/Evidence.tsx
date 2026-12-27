// Author: Animesh Kumar Dubey
import { useState } from "react";
import type { Evidence as Data, LogLine, Service } from "./api";
import { SignalChart } from "./charts";
import { count, percent, SIGNALS, time, words } from "./format";
import { useLive } from "./live";
import { Loaded, Panel, WIDE } from "./parts";

const RANGES: [number, string][] = [[15, "15 minutes"], [60, "1 hour"], [360, "6 hours"], [1440, "24 hours"]];
const place = (name: string) => {
  const found = Object.keys(SIGNALS).indexOf(name);
  return found < 0 ? 99 : found;
};

export function Evidence({ service }: { service?: string }) {
  const services = useLive<Service[]>("/services", 60);
  const [minutes, setMinutes] = useState(60);
  return (
    <Loaded from={services}>
      {(list) => {
        const chosen = service ?? list[0]?.name;
        if (!chosen) return <p className="quiet">No service is registered yet.</p>;
        return (
          <>
            <div className="filters">
              <label>Service<select value={chosen} onChange={(event) => { window.location.hash = `#/evidence/${event.target.value}`; }}>{list.map((one) => <option key={one.name}>{one.name}</option>)}</select></label>
              <label>Time<select value={minutes} onChange={(event) => setMinutes(Number(event.target.value))}>{RANGES.map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
            </div>
            <Shown service={chosen} minutes={minutes} />
            <Logs service={chosen} minutes={minutes} />
          </>
        );
      }}
    </Loaded>
  );
}

function Shown({ service, minutes }: { service: string; minutes: number }) {
  const live = useLive<Data>(`/services/${encodeURIComponent(service)}/evidence?minutes=${minutes}`, 10);
  return (
    <Loaded from={live}>
      {(data) => {
        const changes = data.changes.map((c) => ({ at: c.at, what: c.summary }));
        return (
          <>
            {data.anomaly && <div className={`notice ${data.anomaly.score >= 1 ? "warn" : "good"}`} role="status">{data.anomaly.score >= 1 ? `Something is unusual here (${count(data.anomaly.score, 1)} times the border): ${data.anomaly.reasons.join(", ") || "many signals a little"}.` : "The signals look as they usually do."} <span className="quiet">By {data.anomaly.model}</span></div>}
            <Panel kicker="SIGNALS" title={service}>
              {data.signals.length === 0 ? <p className="quiet">This service said nothing in this time.</p> : (
                <div className="signals">
                  {[...data.signals].sort((a, b) => place(a.name) - place(b.name)).map((one) => <SignalChart key={one.name} name={one.name} points={one.points} changes={changes} />)}
                </div>
              )}
              {changes.length > 0 && <p className="quiet"><i className="key mark" /> A dashed line is a deployment or a changed setting.</p>}
            </Panel>
            <div className="content-grid">
              <Panel kicker="LOGS" title="What it complains about">
                {data.complaints.length === 0 ? <p className="quiet">No warning and no error.</p> : (
                  <ul className="logs">{data.complaints.map((c) => <li key={c.level + c.line}><span className={c.level}>{c.level}</span> {c.line}<br /><time>{count(c.times)} times, last {time(c.last)}</time></li>)}</ul>
                )}
              </Panel>
              <div className="stack">
                <Panel kicker="TRACES" title="Calls to other services">
                  {data.calls.length === 0 ? <p className="quiet">It called no other service in the last hour.</p> : (
                    <div {...WIDE}><table>
                      <thead><tr><th scope="col">To</th><th scope="col">Calls</th><th scope="col">Failed</th><th scope="col">95 of 100 within</th></tr></thead>
                      <tbody>{data.calls.map((c) => <tr key={c.service}><td><a href={`#/evidence/${c.service}`}>{c.service}</a></td><td>{count(c.calls)}</td><td>{percent(c.failing, 1)}</td><td>{count(c.p95)} ms</td></tr>)}</tbody>
                    </table></div>
                  )}
                </Panel>
                <Panel kicker="DEPLOYMENTS AND SETTINGS" title="What changed">
                  {data.changes.length === 0 ? <p className="quiet">Nothing was changed.</p> : (
                    <ol className="timeline">{data.changes.map((c) => <li key={c.at + c.summary}><time dateTime={c.at}>{time(c.at)}</time><b>{words(c.kind)}</b><p>{c.summary}, by {c.by}</p></li>)}</ol>
                  )}
                </Panel>
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

function Logs({ service, minutes }: { service: string; minutes: number }) {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const [everywhere, setEverywhere] = useState(false);
  const query = new URLSearchParams({ text: asked, minutes: String(minutes), ...(!everywhere && { service }) });
  const live = useLive<{ lines: LogLine[] }>(asked ? `/logs?${query}` : null, 15);
  return (
    <Panel kicker="LOGS" title="Search the logs">
      <form className="filters" onSubmit={(event) => { event.preventDefault(); setAsked(text.trim()); }}>
        <label>Words in the line<input value={text} maxLength={200} placeholder="timeout" onChange={(event) => setText(event.target.value)} /></label>
        <label className="choice"><input type="checkbox" checked={everywhere} onChange={(event) => setEverywhere(event.target.checked)} /> In all services</label>
        <button type="submit" disabled={text.trim().length < 2}>Search</button>
      </form>
      {asked && (
        <Loaded from={live}>
          {({ lines }) => lines.length === 0 ? <p className="quiet">No line holds these words.</p> : (
            <ul className="logs">{lines.map((line, i) => <li key={line.at + i}><time dateTime={line.at}>{time(line.at)}</time> <span className={line.level}>{line.level}</span> {line.service}: {line.body}</li>)}</ul>
          )}
        </Loaded>
      )}
    </Panel>
  );
}
