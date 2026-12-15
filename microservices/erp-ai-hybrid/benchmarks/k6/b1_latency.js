// Benchmark 1: End-to-end latency by request class.
//   classA        — baseline ERP flow (no AI): create order
//   classA_ai     — AI *replacement* flow: natural-language order lookup
//   classB_ai     — AI *augmentation* flow: knowledge Q&A (net-new capability)
// Run: k6 run -e GW=http://localhost:8080 b1_latency.js --summary-export results/b1.json
import http from 'k6/http';
import { check } from 'k6';
import { Trend } from 'k6/metrics';
import { authHeaders } from './auth.js';

const GW = __ENV.GW || 'http://localhost:8080';

export function setup() { return { headers: authHeaders(GW) }; }
const DUR = __ENV.DUR || '3m';   // per-scenario duration (shorten for smoke tests)
const VUS = parseInt(__ENV.VUS || '10', 10);
const latA = new Trend('latency_classA', true);
const latAai = new Trend('latency_classA_ai', true);
const latB = new Trend('latency_classB_ai', true);

export const options = {
  scenarios: {
    classA:    { executor: 'constant-vus', vus: VUS, duration: DUR, exec: 'classA' },
    classA_ai: { executor: 'constant-vus', vus: VUS, duration: DUR, exec: 'classAai', startTime: '10s' },
    classB_ai: { executor: 'constant-vus', vus: VUS, duration: DUR, exec: 'classB', startTime: '20s' },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
  },
};

export function classA(data) {
  const res = http.post(`${GW}/api/orders`, JSON.stringify({
    customerId: 1, sku: 'SKU-100', quantity: 1,
  }), { headers: data.headers, tags: { request_class: 'A' } });
  check(res, { 'A: 200': (r) => r.status === 200 });
  latA.add(res.timings.duration);
}

export function classAai(data) {
  const res = http.post(`${GW}/api/orders/nl-lookup`, JSON.stringify({
    query: 'What is the status of order 1?',
  }), { headers: data.headers, tags: { request_class: 'A_ai' } });
  check(res, { 'A_ai: 200': (r) => r.status === 200 });
  latAai.add(res.timings.duration);
}

export function classB(data) {
  const res = http.post(`${GW}/api/v1/assist`, JSON.stringify({
    query: 'What is the return policy for opened electronics?',
  }), { headers: data.headers, tags: { request_class: 'B' } });
  check(res, { 'B: 200': (r) => r.status === 200 });
  latB.add(res.timings.duration);
}
