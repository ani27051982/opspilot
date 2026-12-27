// Author: Animesh Kumar Dubey
// An alert storm at a steady rate and then at twice that rate, while fifty people work in the console.
// All messages are about 200 alerts, so nearly every one is a repeat, as with real monitoring, and one of
// five is the very same message again. run_load.py starts this and afterwards compares the counts with the
// database.
import http from 'k6/http';
import crypto from 'k6/crypto';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';
import { uuidv4 } from './uuid.js';

const API = 'http://localhost:3000';
const TOKENS = 'http://localhost:8084/realms/opspilot/protocol/openid-connect/token';
const PEOPLE = JSON.parse(open('/results/people.json'));
const RUN = __ENV.RUN;
const FAULTS = Number(__ENV.FAULTS);
const SECRET = 'local-estate-secret';
const seconds = (t) => parseInt(t, 10) * (t.endsWith('m') ? 60 : 1);
const WARMUP = __ENV.WARMUP || '30s';
const NORMAL = __ENV.NORMAL || '3m';
const PEAK = __ENV.PEAK || '1m';
const RATE = 200;

const sent = new Counter('alerts_sent');
const other = new Counter('unplanned_answers');
const again = new Counter('told_to_repeat');
const normal = new Trend('normal_ms', true);
const peak = new Trend('peak_ms', true);
const people = new Trend('people_ms', true);

const at = (start, rate, duration, stage) => ({
  executor: 'constant-arrival-rate',
  startTime: `${start}s`,
  rate,
  timeUnit: '1s',
  duration,
  preAllocatedVUs: 60,
  maxVUs: 800,
  exec: 'alert',
  env: { STAGE: stage },
});
const whole = seconds(WARMUP) + seconds(NORMAL) + seconds(PEAK);
export const options = {
  scenarios: {
    // A JVM is slow in its first seconds, so they are not measured.
    warmup: at(0, RATE / 4, WARMUP, 'warmup'),
    normal: at(seconds(WARMUP), RATE, NORMAL, 'normal'),
    peak: at(seconds(WARMUP) + seconds(NORMAL), RATE * 2, PEAK, 'peak'),
    console: { executor: 'constant-vus', vus: 50, duration: `${whole}s`, exec: 'person', gracefulStop: '5s' },
  },
  thresholds: {
    normal_ms: ['p(95)<300'],
    peak_ms: ['p(95)<2500'],
    people_ms: ['p(95)<800'],
    unplanned_answers: ['count==0'],
    dropped_iterations: ['count<300'],
    told_to_repeat: ['count<1000'],
  },
};

function signed(body, key) {
  const path = '/api/v1/alerts';
  const now = Math.floor(Date.now() / 1000);
  const signature = crypto.hmac('sha256', SECRET, `${now}.${path}.${body}`, 'hex');
  const headers = { 'Content-Type': 'application/json', 'Idempotency-Key': key, 'X-Source': 'estate', 'X-Signed-At': `${now}`, 'X-Signature': signature };
  return http.post(`${API}${path}`, body, { headers, tags: { name: 'alert' } });
}

const KINDS = ['HighErrorRate', 'SlowResponses', 'HighCpu', 'HighMemory', 'ConsumerLag'];
let last = null;
export function alert() {
  // One of five is a repeat of the very same message, as after a lost answer.
  if (!last || Math.random() > 0.2) {
    const fault = Math.floor(Math.random() * FAULTS);
    const kind = KINDS[Math.floor(Math.random() * KINDS.length)];
    const body = { service: `${RUN}-${fault}`, name: kind, severity: 'WARNING', status: 'FIRING', summary: `${kind} in the load test`, startedAt: '2026-01-01T00:00:00Z' };
    last = { body: JSON.stringify(body), key: uuidv4() };
  }
  let answer = signed(last.body, last.key);
  if (__ENV.STAGE !== 'warmup') (__ENV.STAGE === 'peak' ? peak : normal).add(answer.timings.duration);
  for (let turn = 0; turn < 5 && (answer.status === 429 || answer.status === 503); turn++) {
    again.add(1);
    sleep(1 + turn);
    answer = signed(last.body, last.key);
  }
  if (check(answer, { taken: (r) => r.status === 202 })) sent.add(1);
  else {
    other.add(1);
    if (Math.random() < 0.05) console.error(`alert: ${answer.status} ${String(answer.body).slice(0, 200)}`);
  }
}

let session = { since: 0 };
function human() {
  if (Date.now() - session.since > 200000) {
    const refresh = session.refresh || PEOPLE[(__VU - 1) % PEOPLE.length].refresh;
    const answer = http.post(TOKENS, { grant_type: 'refresh_token', client_id: 'opspilot-console', refresh_token: refresh }, { tags: { name: 'token' } });
    if (answer.status !== 200) throw new Error(`Signing in again failed: ${answer.status} ${answer.body}`);
    session = { token: answer.json('access_token'), refresh: answer.json('refresh_token'), since: Date.now() };
  }
  return session.token;
}

export function person() {
  let incidents = [];
  for (const path of ['/overview', '/incidents', '/changes?waiting=true', '/incident']) {
    if (path === '/incident' && incidents.length === 0) continue;
    const address = path === '/incident' ? `/incidents/${incidents[__VU % incidents.length].id}` : path;
    const answer = http.get(`${API}/api/v1${address}`, { headers: { Authorization: `Bearer ${human()}` }, tags: { name: path } });
    people.add(answer.timings.duration);
    if (!check(answer, { shown: (r) => r.status === 200 })) {
      other.add(1);
      if (Math.random() < 0.05) console.error(`${path}: ${answer.status} ${String(answer.body).slice(0, 200)}`);
    } else if (path === '/incidents') incidents = answer.json('incidents');
    sleep(1 + Math.random());
  }
  sleep(3 + Math.random() * 3);
}

export function handleSummary(data) {
  const value = (name, stat) => (data.metrics[name] ? data.metrics[name].values[stat] : 0);
  const result = {
    sent: value('alerts_sent', 'count'),
    unplanned: value('unplanned_answers', 'count'),
    told_to_repeat: value('told_to_repeat', 'count'),
    dropped: value('dropped_iterations', 'count'),
    normal_median_ms: Math.round(value('normal_ms', 'med')),
    normal_p95_ms: Math.round(value('normal_ms', 'p(95)')),
    peak_p95_ms: Math.round(value('peak_ms', 'p(95)')),
    people_p95_ms: Math.round(value('people_ms', 'p(95)')),
  };
  return { stdout: `${JSON.stringify(result, null, 2)}\n`, '/results/summary.json': JSON.stringify(result) };
}
