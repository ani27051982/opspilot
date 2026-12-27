// Author: Animesh Kumar Dubey
import type { AgentRun, AnomalyReport } from "./api";
import { count, percent, time } from "./format";
import { useLive } from "./live";
import { Loaded, Panel, RunState, WIDE } from "./parts";

const took = (run: AgentRun) => (run.finishedAt ? `${count((Date.parse(run.finishedAt) - Date.parse(run.startedAt)) / 1000)} s` : "Running");

export function AgentRuns() {
  const runs = useLive<AgentRun[]>("/agent-runs", 5);
  const models = useLive<{ anomaly: AnomalyReport }>("/models", 60);
  return (
    <div className="stack">
      <Panel kicker="SIX AGENTS AND A GUARD, ONE ANSWER" title="Investigations">
        <Loaded from={runs}>
          {(list) => list.length === 0 ? <p className="quiet">The agents had nothing to do yet.</p> : (
            <div {...WIDE}>
              <table>
                <thead><tr>{["Incident", "Result", "Cause", "Sure", "Asked the model", "Took", "Started"].map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
                <tbody>
                  {list.map((run) => (
                    <tr key={run.runId}>
                      <td><a className="case-link" href={`#/incidents/${run.incidentId}`}>{run.number}</a><small>{run.title}</small></td>
                      <td><RunState of={run.status} />{run.reason && <small>{run.reason}</small>}</td>
                      <td>{run.rootCauseTitle ?? "None"}</td>
                      <td>{run.confidence === null ? "" : percent(run.confidence)}</td>
                      <td>{run.modelCalls === null ? "" : `${count(run.modelCalls)} times`}</td>
                      <td>{took(run)}</td>
                      <td>{time(run.startedAt)}<small>by {run.requestedBy}</small></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Loaded>
      </Panel>
      <Panel kicker="TRAINED ON MADE-UP SIGNALS" title="The model that spots unusual signals">
        <Loaded from={models}>
          {({ anomaly }) => (
            <>
              <p>Version {anomaly.version}, trained with {anomaly.framework} on {count(anomaly.trainedOn)} ordinary windows of five minutes. On {count(anomaly.testedOn)} others it raised a false alarm in {percent(anomaly.falseAlarms, 2)}.</p>
              <div {...WIDE}>
                <table>
                  <thead><tr><th scope="col">Kind of trouble</th><th scope="col">Found</th></tr></thead>
                  <tbody>{Object.entries(anomaly.found).map(([name, share]) => <tr key={name}><td>{name.charAt(0).toUpperCase() + name.slice(1)}</td><td>{percent(share, 1)}</td></tr>)}</tbody>
                </table>
              </div>
              <p className="quiet">These numbers come from made-up data that was kept out of the training. Real services would give other ones.</p>
            </>
          )}
        </Loaded>
      </Panel>
    </div>
  );
}
