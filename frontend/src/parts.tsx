// Author: Animesh Kumar Dubey
import type { ReactNode } from "react";
import type { ChangeStatus, IncidentLine, Run, Severity as Level } from "./api";
import { words } from "./format";
import type { Live } from "./live";

export function Panel({ kicker, title, side, children }: { kicker: string; title: string; side?: ReactNode; children: ReactNode }) {
  return (
    <section className="panel" aria-label={title}>
      <div className="panel-heading">
        <div>
          <span className="eyebrow">{kicker}</span>
          <h2>{title}</h2>
        </div>
        {side}
      </div>
      {children}
    </section>
  );
}

/** Shows data as soon as there is some, and a note when the newest try did not work. */
export function Loaded<T>({ from, children }: { from: Live<T>; children: (data: T) => ReactNode }) {
  return (
    <>
      {from.error && (
        <div className="notice bad" role="alert">
          {from.error}
          {from.data && " What you see is the last answer."}
        </div>
      )}
      {from.data ? children(from.data) : !from.error && <p className="quiet" role="status">Loading</p>}
    </>
  );
}

export const Refusal = ({ text }: { text?: string }) => (text ? <div className="notice bad" role="alert">{text}</div> : null);

export const Severity = ({ of }: { of: Level }) => <span className={`severity ${of}`}>{of.replace("SEV", "SEV ")}</span>;

const INCIDENT = {
  INVESTIGATING: ["The agents look into it", "moving"],
  READY: ["Advice is ready", "second"],
  NEEDS_PERSON: ["Needs a person", "review"],
  CHANGING: ["A change is on its way", "moving"],
  MONITORING: ["Repaired, being watched", "approved"],
  CLOSED: ["Closed", "none"],
} as const;

export function IncidentState({ of }: { of: Pick<IncidentLine, "status" | "outcome"> }) {
  const [text, look] = INCIDENT[of.status];
  return <span className={`status ${look}`}>{of.outcome ? `Closed, ${words(of.outcome).toLowerCase()}` : text}</span>;
}

const CHANGE: Record<ChangeStatus, [string, string]> = {
  REQUESTED: ["Asking the policy", "moving"],
  SIMULATING: ["Trying it in the sandbox", "moving"],
  WAITING_APPROVAL: ["Waits for an approval", "review"],
  APPROVED: ["Approved", "moving"],
  RUNNING: ["The command is on its way", "moving"],
  CHECKING: ["Checking whether it helped", "moving"],
  UNDOING: ["Being undone", "moving"],
  DENIED: ["The policy says no", "rejected"],
  SIMULATION_FAILED: ["Did not help in the simulation", "rejected"],
  REJECTED: ["Rejected", "rejected"],
  EXPIRED: ["Nobody decided in time", "rejected"],
  VERIFIED: ["It helped", "approved"],
  UNDONE: ["It did not help and was undone", "review"],
  NEEDS_PERSON: ["Needs a person", "rejected"],
};
export const ChangeState = ({ of }: { of: ChangeStatus }) => <span className={`status ${CHANGE[of][1]}`}>{CHANGE[of][0]}</span>;

const RUN: Record<Run["status"], [string, string]> = {
  RUNNING: ["Running", "moving"],
  DONE: ["Found the cause", "approved"],
  NEEDS_PERSON: ["Not sure enough", "review"],
  FAILED: ["Could not finish", "rejected"],
  TIMED_OUT: ["No answer in time", "rejected"],
};
export const RunState = ({ of }: { of: Run["status"] }) => <span className={`status ${RUN[of][1]}`}>{RUN[of][0]}</span>;

/** Facts are numbered, and every claim links to the facts that it rests on. */
export const Facts = ({ ids }: { ids: string[] }) => (
  <>{ids.map((id) => <a key={id} className="fact" href={`#${id}`} onClick={(event) => { event.preventDefault(); document.getElementById(id)?.scrollIntoView({ block: "center" }); }}>{id}</a>)}</>
);

/** Around a table. A wide one scrolls sideways, and the keyboard has to reach it for that. */
export const WIDE = { className: "table-wrap", tabIndex: 0, role: "group", "aria-label": "Table" };
