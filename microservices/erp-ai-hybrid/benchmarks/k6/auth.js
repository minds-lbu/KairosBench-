// Shared auth helper: logs in once (in setup) and returns request headers with a
// Bearer JWT. The gateway enforces auth by default; run with -e AUTH=off (or set
// GATEWAY_AUTH_ENABLED=false on the stack) to skip it for a clean baseline.
import http from 'k6/http';

export function authHeaders(gw) {
  const base = { 'Content-Type': 'application/json' };
  if ((__ENV.AUTH || 'on') === 'off') return base;
  const user = __ENV.AUTH_USER || 'erp-admin';
  const pass = __ENV.AUTH_PASSWORD || 'erp-admin-pw';
  const res = http.post(`${gw}/api/auth/login`,
    JSON.stringify({ username: user, password: pass }),
    { headers: base });
  const token = res.json('token');
  if (!token) throw new Error(`login failed (HTTP ${res.status}) — is auth-service seeded?`);
  return { ...base, Authorization: `Bearer ${token}` };
}
