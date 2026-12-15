// Benchmark 4: Scalability — ramp 100 / 500 / 1000 VUs against one request class.
// Run per class:
//   k6 run -e GW=... -e CLASS=A       b4_scalability.js --summary-export results/b4_A.json
//   k6 run -e GW=... -e CLASS=B_ai    b4_scalability.js --summary-export results/b4_Bai.json
import http from 'k6/http';
import { check } from 'k6';
import { authHeaders } from './auth.js';

const GW = __ENV.GW || 'http://localhost:8080';
const CLASS = __ENV.CLASS || 'A';

export function setup() { return { headers: authHeaders(GW) }; }

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '2m', target: 100 },
        { duration: '3m', target: 100 },
        { duration: '2m', target: 500 },
        { duration: '3m', target: 500 },
        { duration: '2m', target: 1000 },
        { duration: '3m', target: 1000 },
        { duration: '1m', target: 0 },
      ],
    },
  },
};

export default function (data) {
  const headers = data.headers;
  let res;
  if (CLASS === 'A') {
    res = http.post(`${GW}/api/orders`, JSON.stringify({
      customerId: 1, sku: 'SKU-100', quantity: 1 }), { headers });
  } else {
    res = http.post(`${GW}/api/v1/assist`, JSON.stringify({
      query: 'How long do stock reservations last?' }), { headers });
  }
  check(res, { ok: (r) => r.status === 200 });
}
