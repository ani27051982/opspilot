// Author: Animesh Kumar Dubey
const number = (digits: number, options: Intl.NumberFormatOptions = {}) =>
  new Intl.NumberFormat("en-GB", { maximumFractionDigits: digits, ...options });

export const count = (value: number, digits = 0) => number(digits).format(value);
export const percent = (share: number, digits = 0) => number(digits, { style: "percent" }).format(share);

export const time = (at: string) =>
  new Date(at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const clock = (at: string) => new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
/** A whole day of a report. Reports count in UTC, and west of it the day would become the one before. */
export const day = (at: string) => new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

const span = (minutes: number) => {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} h ${minutes % 60} min` : `${Math.floor(hours / 24)} days`;
};
export const duration = (minutes: number) => span(Math.round(minutes));
export const since = (at: string, now = Date.now()) => span(Math.max(Math.round((now - Date.parse(at)) / 60_000), 0));

/** How long somebody still has, or that it is too late. */
export function left(until: string, now = Date.now()): string {
  const minutes = Math.round((Date.parse(until) - now) / 60_000);
  return minutes <= 0 ? "Time is over" : `${span(minutes)} left`;
}

/** "BAD_DEPLOY" and "change.approved" as words. */
export const words = (code: string) => {
  const text = code.replace(/[._-]/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
};

type Signal = { name: string; show: (value: number) => string };
const share = (value: number) => percent(value, 1);
/** The signals in the order in which people look at them. */
export const SIGNALS: Record<string, Signal> = {
  error_rate: { name: "Failing requests", show: share },
  latency_p95_ms: { name: "Response time, 95 of 100", show: (value) => `${count(value)} ms` },
  request_rate: { name: "Requests a second", show: (value) => count(value, 1) },
  cpu: { name: "Processor in use", show: share },
  memory: { name: "Memory in use", show: share },
  pool_usage: { name: "Database connections in use", show: share },
  queue_lag: { name: "Messages that wait", show: (value) => count(value) },
  restarts: { name: "Restarts", show: (value) => count(value) },
  replicas: { name: "Replicas", show: (value) => count(value) },
};
export const signal = (name: string): Signal => SIGNALS[name] ?? { name: words(name), show: (value) => count(value, 2) };
