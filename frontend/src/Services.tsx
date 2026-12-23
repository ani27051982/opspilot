// Author: Animesh Kumar Dubey
import { useState } from "react";
import { has, put, type Impact, type IncidentPage, type Service } from "./api";
import { count } from "./format";
import { useAction, useLive } from "./live";
import { Loaded, Panel, Refusal } from "./parts";

/** A service that others call but that never registered has no team. */
type Graph = { services: { name: string; team: string | null; tier: number | null }[]; calls: { from: string; to: string }[] };

/** A column for each step away from the services that nobody calls. A circle of calls ends the walk. */
export function columns({ services, calls }: Graph): string[][] {
  const depth = new Map(services.map((s) => [s.name, 0]));
  for (let round = 0; round < services.length; round++) {
    let moved = false;
    for (const { from, to } of calls) {
      const next = Math.min(depth.get(from)! + 1, services.length - 1);
      if (depth.get(to)! < next) {
        depth.set(to, next);
        moved = true;
      }
    }
    if (!moved) break;
  }
  const found: string[][] = [];
  for (const [name, at] of depth) (found[at] ??= []).push(name);
  return found.filter(Boolean);
}

const BOX = { width: 168, height: 46, across: 226, down: 66 };

function ServiceMap({ graph, chosen, hot }: { graph: Graph; chosen?: string; hot: Set<string> }) {
  const layers = columns(graph);
  const tallest = Math.max(...layers.map((layer) => layer.length));
  const place = new Map(layers.flatMap((layer, x) => layer.map((name, y) => [name, { x: 4 + x * BOX.across, y: 4 + (y + (tallest - layer.length) / 2) * BOX.down }] as const)));
  const width = 8 + (layers.length - 1) * BOX.across + BOX.width;
  const height = 8 + (tallest - 1) * BOX.down + BOX.height;
  const known = new Map(graph.services.map((s) => [s.name, s.team && `Tier ${s.tier}, ${s.team}`]));
  const about = (name: string) => known.get(name) || "Not registered";
  return (
    <div className="table-wrap">
      <svg className="map" viewBox={`0 0 ${width} ${height}`} style={{ minWidth: Math.min(width, 760) }} role="group" aria-label="Services and the calls between them">
        {graph.calls.map(({ from, to }) => {
          const [a, b] = [place.get(from)!, place.get(to)!];
          const [x1, y1, x2, y2] = [a.x + BOX.width, a.y + BOX.height / 2, b.x, b.y + BOX.height / 2];
          return <path key={`${from} ${to}`} className={hot.has(from) && hot.has(to) ? "wire hot" : "wire"} d={`M${x1},${y1}C${x1 + 32},${y1} ${x2 - 32},${y2} ${x2},${y2}`} />;
        })}
        {[...place].map(([name, at]) => (
          <a key={name} href={`#/services/${name}`} className={[hot.has(name) && "hot", name === chosen && "chosen"].filter(Boolean).join(" ")}>
            <rect x={at.x} y={at.y} width={BOX.width} height={BOX.height} rx={9} />
            <text x={at.x + 12} y={at.y + 20}>{name}</text>
            <text className="small" x={at.x + 12} y={at.y + 37}>{about(name)}</text>
          </a>
        ))}
      </svg>
    </div>
  );
}

export function Services({ chosen }: { chosen?: string }) {
  const list = useLive<Service[]>("/services", 30);
  const graph = useLive<Graph>("/service-map", 30);
  const impact = useLive<{ impact: Impact[] }>(chosen ? `/services/${encodeURIComponent(chosen)}/impact` : null, 30);
  const hot = new Set(chosen ? [chosen, ...(impact.data?.impact.map((one) => one.service) ?? [])] : []);
  const service = list.data?.find((one) => one.name === chosen);
  return (
    <div className="stack">
      <Panel kicker="FROM THE LEFT TO THE RIGHT" title="Map of services">
        <Loaded from={graph}>{(data) => data.services.length === 0 ? <p className="quiet">No service is registered yet.</p> : <ServiceMap graph={data} chosen={chosen} hot={hot} />}</Loaded>
        <p className="quiet">{chosen ? `Orange is everything that notices when ${chosen} fails.` : "Choose a service to see who notices when it fails."}</p>
      </Panel>
      {service && (
        <div className="content-grid">
          <Panel kicker="WHO NOTICES" title={`When ${service.name} fails`} side={<a className="text-link" href={`#/evidence/${service.name}`}>Its signals</a>}>
            <Loaded from={impact}>
              {(data) => data.impact.length === 0 ? <p className="quiet">No other service depends on it.</p> : (
                <ul className="evidence">{data.impact.map((one) => <li key={one.service}><b>{one.service}</b>, tier {one.tier}<br /><small className="quiet">{one.path.join(" calls ")}</small></li>)}</ul>
              )}
            </Loaded>
            <Open service={service.name} />
          </Panel>
          <Edit key={service.name + service.updatedBy + service.dependsOn.join()} service={service} all={list.data!} reload={async () => { await Promise.all([list.reload(), graph.reload()]); }} />
        </div>
      )}
      <Panel kicker="REGISTERED BY DEPLOYMENTS" title="All services">
        <Loaded from={list}>
          {(services) => (
            <div className="table-wrap">
              <table>
                <thead><tr>{["Service", "Team", "Tier", "Language", "Calls"].map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
                <tbody>{services.map((one) => <tr key={one.name}><td><a href={`#/services/${one.name}`}>{one.name}</a></td><td>{one.team}</td><td>{one.tier}</td><td>{one.language ?? "Not given"}</td><td className="long">{one.dependsOn.join(", ") || "Nobody"}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </Loaded>
      </Panel>
    </div>
  );
}

function Open({ service }: { service: string }) {
  const live = useLive<IncidentPage>(`/incidents?service=${encodeURIComponent(service)}`, 15);
  return live.data && live.data.total > 0 ? <p className="notice warn"><a href={`#/incidents/${live.data.incidents[0].id}`}>{count(live.data.total)} open {live.data.total === 1 ? "incident" : "incidents"}</a></p> : null;
}

function Edit({ service, all, reload }: { service: Service; all: Service[]; reload: () => Promise<void> }) {
  const [team, setTeam] = useState(service.team);
  const [tier, setTier] = useState(service.tier);
  const [dependsOn, setDependsOn] = useState(service.dependsOn);
  const { busy, error, run } = useAction();
  if (!has("PLATFORM_ADMIN"))
    return (
      <Panel kicker="IN THE CATALOG" title={service.name}>
        <p>Team {service.team}, tier {service.tier}. Calls {service.dependsOn.join(", ") || "nobody"}.</p>
        <p className="quiet">{service.edited ? `Changed by ${service.updatedBy}.` : "As its last deployment said."} A platform admin can change it.</p>
      </Panel>
    );
  return (
    <Panel kicker="IN THE CATALOG" title={`Change ${service.name}`}>
      <form onSubmit={(event) => { event.preventDefault(); void run(async () => { await put(`/services/${encodeURIComponent(service.name)}`, { team: team.trim(), tier, dependsOn }); await reload(); }); }}>
        <Refusal text={error} />
        <label>Team<input value={team} maxLength={80} onChange={(event) => setTeam(event.target.value)} /></label>
        <label>Tier<select value={tier} onChange={(event) => setTier(Number(event.target.value))}>{[1, 2, 3, 4].map((level) => <option key={level}>{level}</option>)}</select></label>
        <fieldset>
          <legend>Calls</legend>
          {all.filter((one) => one.name !== service.name).map((one) => (
            <label key={one.name} className="choice"><input type="checkbox" checked={dependsOn.includes(one.name)} onChange={(event) => setDependsOn(event.target.checked ? [...dependsOn, one.name] : dependsOn.filter((name) => name !== one.name))} /> {one.name}</label>
          ))}
        </fieldset>
        <button type="submit" disabled={busy || !team.trim()}>Save</button>
        <p className="quiet">What a person saved stays, also after the next deployment.</p>
      </form>
    </Panel>
  );
}
