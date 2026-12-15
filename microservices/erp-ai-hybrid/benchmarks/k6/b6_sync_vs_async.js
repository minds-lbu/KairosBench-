// Benchmark 6 (headline experiment): sync request/response vs event-driven AI.
//   MODE=sync  — POST /api/v1/assist and wait
//   MODE=async — POST /api/v1/assist/async then poll until done (measures
//                submit latency, completion latency, and poll overhead separately)
// Run:
//   k6 run -e GW=... -e MODE=sync  b6_sync_vs_async.js --summary-export results/b6_sync.json
//   k6 run -e GW=... -e MODE=async b6_sync_vs_async.js --summary-export results/b6_async.json
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Counter } from 'k6/metrics';
import { authHeaders } from './auth.js';

const GW = __ENV.GW || 'http://localhost:8080';
const MODE = __ENV.MODE || 'sync';

export function setup() { return { headers: authHeaders(GW) }; }

const submitLat = new Trend('async_submit_latency', true);
const completionLat = new Trend('completion_latency', true);
const pollCount = new Counter('poll_requests');

export const options = {
  scenarios: {
    load: { executor: 'constant-arrival-rate', rate: 20, timeUnit: '1s',
            duration: '5m', preAllocatedVUs: 200, maxVUs: 1500 },
  },
};

const body = JSON.stringify({ query: 'What is the express shipping option?' });

export default function (data) {
  const headers = data.headers;
  if (MODE === 'sync') {
    const t0 = Date.now();
    const res = http.post(`${GW}/api/v1/assist`, body, { headers });
    check(res, { 'sync 200': (r) => r.status === 200 });
    completionLat.add(Date.now() - t0);
    return;
  }

  const t0 = Date.now();
  const submit = http.post(`${GW}/api/v1/assist/async`, body, { headers });
  submitLat.add(Date.now() - t0);
  if (!check(submit, { 'submitted': (r) => r.status === 200 })) return;

  const id = submit.json('requestId');
  for (let i = 0; i < 120; i++) {
    sleep(0.25);
    const poll = http.get(`${GW}/api/v1/assist/async/${id}`, { headers });
    pollCount.add(1);
    if (poll.status === 200) {
      completionLat.add(Date.now() - t0);
      return;
    }
  }
}
