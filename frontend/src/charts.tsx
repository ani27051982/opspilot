// Author: Animesh Kumar Dubey
import { useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Hour, Point } from "./api";
import { clock, count, signal, time } from "./format";

const RIGHT = 10;

/** Round steps, so that the axis reads 2, 4, 6 and not 1.7, 3.4, 5.1. */
export function ticks(low: number, high: number, about = 4): number[] {
  const rough = (high - low) / about || 1;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((factor) => factor * power).find((candidate) => candidate >= rough * 0.999)!;
  const found = [];
  for (let at = Math.ceil(low / step); at * step <= high * 1.000001; at++) found.push(at * step);
  return found;
}

/** Moves the marked position with the pointer and with the arrow keys. */
function useMark(size: number, width: number, place: (x: number) => number) {
  const [mark, setMark] = useState<number>();
  const inside = (index: number) => Math.min(Math.max(index, 0), size - 1);
  return {
    mark,
    events: {
      tabIndex: 0,
      onPointerMove: (event: PointerEvent<SVGSVGElement>) => {
        const box = event.currentTarget.getBoundingClientRect();
        setMark(inside(place(((event.clientX - box.left) / (box.width || 1)) * width)));
      },
      onPointerLeave: () => setMark(undefined),
      onBlur: () => setMark(undefined),
      onKeyDown: (event: KeyboardEvent) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (step) setMark((old) => inside((old ?? (step > 0 ? -1 : size)) + step));
      },
    },
  };
}

function Numbers({ head, rows }: { head: string[]; rows: string[][] }) {
  return (
    <details className="numbers">
      <summary>Show the numbers</summary>
      <table>
        <thead><tr>{head.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row[0]}>{row.map((cell, i) => <td key={head[i]}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </details>
  );
}

const W = 420;
const H = 150;
const L = 52;

/** One signal of one service over time. Deployments and changed settings are dashed lines across it. */
export function SignalChart({ name, points, changes }: { name: string; points: Point[]; changes: { at: string; what: string }[] }) {
  const { name: title, show } = signal(name);
  const top = Math.max(...points.map((p) => p.value), 0) * 1.12 || 1;
  const [from, to] = [Date.parse(points[0].at), Date.parse(points.at(-1)!.at)];
  const x = (at: number) => L + ((at - from) / (to - from || 1)) * (W - L - RIGHT);
  const y = (value: number) => 8 + (1 - value / top) * (H - 8 - 24);
  const step = (W - L - RIGHT) / Math.max(points.length - 1, 1);
  const { mark, events } = useMark(points.length, W, (at) => Math.round((at - L) / step));
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(Date.parse(p.at)).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  const shown = changes.filter((change) => Date.parse(change.at) >= from && Date.parse(change.at) <= to);
  const every = Math.max(Math.ceil(points.length / 12), 1);
  return (
    <figure className="chart">
      <h3>{title}<span>now {show(points.at(-1)!.value)}</span></h3>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title} from ${clock(points[0].at)} to ${clock(points.at(-1)!.at)}, now ${show(points.at(-1)!.value)}`} {...events}>
        {ticks(0, top, 3).map((value) => (
          <g key={value}>
            <line className="grid" x1={L} x2={W - RIGHT} y1={y(value)} y2={y(value)} />
            <text className="axis" x={L - 6} y={y(value) + 4} textAnchor="end">{show(value)}</text>
          </g>
        ))}
        <text className="axis" x={L} y={H - 5}>{clock(points[0].at)}</text>
        <text className="axis" x={W - RIGHT} y={H - 5} textAnchor="end">{clock(points.at(-1)!.at)}</text>
        {shown.map((change) => <line key={change.at + change.what} className="mark" x1={x(Date.parse(change.at))} x2={x(Date.parse(change.at))} y1={8} y2={H - 24}><title>{change.what}</title></line>)}
        <path className="line first" d={line} />
        {mark !== undefined && <line className="cross" x1={x(Date.parse(points[mark].at))} x2={x(Date.parse(points[mark].at))} y1={8} y2={H - 24} />}
      </svg>
      {mark !== undefined && (
        <div className="tip" role="status" style={{ left: `${Math.min(Math.max((x(Date.parse(points[mark].at)) / W) * 100, 22), 78)}%` }}>
          <b>{time(points[mark].at)}</b>
          <span><i className="key first" /><strong>{show(points[mark].value)}</strong></span>
        </div>
      )}
      <Numbers head={["At", title]} rows={points.filter((_, i) => i % every === 0).map((p) => [time(p.at), show(p.value)])} />
    </figure>
  );
}

const WIDTH = 720;
const HEIGHT = 230;
const LEFT = 40;

/** Alerts of the last 24 hours, next to the few incidents that came of them. */
export function Hours({ hours }: { hours: Hour[] }) {
  const most = Math.max(...hours.map((h) => h.alerts), 4);
  const bottom = HEIGHT - 26;
  const y = (value: number) => bottom - (value / most) * (bottom - 12);
  const wide = (WIDTH - LEFT - RIGHT) / hours.length;
  const { mark, events } = useMark(hours.length, WIDTH, (at) => Math.floor((at - LEFT) / wide));
  const bar = (value: number, at: number, look: string) => value > 0 && <rect className={look} x={at} width={wide / 2 - 3} y={y(value)} height={bottom - y(value)} rx={3} />;
  return (
    <figure className="chart">
      <figcaption className="legend">
        <span><i className="key box first" />New alerts</span>
        <span><i className="key box second" />Incidents</span>
      </figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Alerts and incidents of each of the last 24 hours" {...events}>
        {ticks(0, most).filter(Number.isInteger).map((value) => (
          <g key={value}>
            <line className="grid" x1={LEFT} x2={WIDTH - RIGHT} y1={y(value)} y2={y(value)} />
            <text className="axis" x={LEFT - 8} y={y(value) + 4} textAnchor="end">{count(value)}</text>
          </g>
        ))}
        {hours.map((h, i) => (
          <g key={h.hour} className={mark === i ? "bar marked" : "bar"}>
            {bar(h.alerts, LEFT + i * wide + 2, "first")}
            {bar(h.incidents, LEFT + (i + 0.5) * wide + 1, "second")}
            {i % 4 === 3 && <text className="axis" x={LEFT + (i + 0.5) * wide} y={HEIGHT - 7} textAnchor="middle">{clock(h.hour)}</text>}
          </g>
        ))}
      </svg>
      {mark !== undefined && (
        <div className="tip" role="status" style={{ left: `${Math.min(Math.max(((LEFT + (mark + 0.5) * wide) / WIDTH) * 100, 14), 86)}%` }}>
          <b>From {clock(hours[mark].hour)}</b>
          <span><i className="key first" /><strong>{count(hours[mark].alerts)}</strong> New alerts</span>
          <span><i className="key second" /><strong>{count(hours[mark].incidents)}</strong> Incidents</span>
        </div>
      )}
      <Numbers head={["From", "New alerts", "Incidents"]} rows={hours.map((h) => [clock(h.hour), count(h.alerts), count(h.incidents)])} />
    </figure>
  );
}
