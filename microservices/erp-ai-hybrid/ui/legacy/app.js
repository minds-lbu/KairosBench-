/* ============================================================================
   ERP AI-HYBRID · OPERATIONS CONSOLE
   Vanilla ES2020. No framework, no build step — see ui/Dockerfile for why.
   Everything is called through /api, which nginx proxies to api-gateway, so the
   console is subject to exactly the same JWT gate as any other client.
   ========================================================================= */
'use strict';

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const state = {
  token: sessionStorage.getItem('erp.token') || '',
  user:  sessionStorage.getItem('erp.user')  || '',
  assistMode: 'B',
};

/* ---- transport ---------------------------------------------------------- */

class ApiError extends Error {
  constructor(status, detail) { super(detail || ('HTTP ' + status)); this.status = status; }
}

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch('/api' + path, {
    method,
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(state.token ? { Authorization: 'Bearer ' + state.token } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  // The gateway is the JWT boundary. A 401 means the session is over, not that the
  // request was malformed — drop straight back to the gate rather than rendering
  // half a console full of empty tables.
  if (res.status === 401) { signOut(); throw new ApiError(401, 'session expired'); }

  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }

  if (!res.ok) {
    // Only a JSON body is something the API actually said. A string body here is the
    // proxy talking — nginx's 502 page rendered verbatim once, markup and all, across
    // the sign-in gate. Anything that did not parse gets a phrase, not an echo.
    const fromApi = (data && typeof data === 'object') ? (data.detail || data.message) : '';
    const proxied = { 502: 'gateway unreachable', 503: 'service unavailable',
                      504: 'gateway timed out' }[res.status];
    throw new ApiError(res.status, fromApi || proxied || `request failed (${res.status})`);
  }
  return data;
}

const esc = s => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const num = (v, d = 2) => (v === null || v === undefined || v === '') ? '—' : Number(v).toFixed(d);
const int = v => (v === null || v === undefined) ? '—' : Number(v).toLocaleString();

/* ---- session ------------------------------------------------------------ */

function signedIn(user) {
  state.user = user;
  sessionStorage.setItem('erp.user', user);
  $('#gate').classList.add('hidden');
  $('#shell').classList.remove('hidden');
  $('#who').textContent = user;
  route();
  probeLink();
}

function signOut() {
  state.token = ''; state.user = '';
  sessionStorage.removeItem('erp.token');
  sessionStorage.removeItem('erp.user');
  $('#shell').classList.add('hidden');
  $('#gate').classList.remove('hidden');
}

$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('#gateErr'); err.textContent = '';
  try {
    const r = await api('/auth/login', {
      method: 'POST',
      body: { username: $('#u').value.trim(), password: $('#p').value },
    });
    state.token = r.token;
    sessionStorage.setItem('erp.token', r.token);
    signedIn($('#u').value.trim());
  } catch (ex) {
    err.textContent = ex.status === 401 ? '// credentials rejected' : '// ' + ex.message;
  }
});

$('#logout').addEventListener('click', signOut);

/* ---- link lamp — the one green element -------------------------------- */

async function probeLink() {
  const lamp = $('#lamp'), txt = $('#linkTxt');
  try {
    await api('/auth/validate');
    lamp.className = 'lamp up'; txt.textContent = 'LINK / NOMINAL';
  } catch {
    lamp.className = 'lamp down'; txt.textContent = 'LINK / DEGRADED';
  }
}

setInterval(() => { if (state.token) probeLink(); }, 30000);
setInterval(() => { $('#clock').textContent = new Date().toISOString().slice(11, 19) + 'Z'; }, 1000);

/* ---- routing ------------------------------------------------------------ */

const loaders = {};

function route() {
  const pane = (location.hash || '#overview').slice(1);
  $$('.pane').forEach(p => p.classList.toggle('on', p.id === 'pane-' + pane));
  $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.pane === pane));
  $('#crumb').textContent = pane.toUpperCase();
  if (loaders[pane]) loaders[pane]();
}

window.addEventListener('hashchange', route);
$$('[data-reload]').forEach(b => b.addEventListener('click', () => loaders[b.dataset.reload]?.()));

/* ---- 01 overview -------------------------------------------------------- */

const CLASSES = [
  ['A',  'Baseline ERP flow, no AI involvement',            'POST /api/orders'],
  ["A′", 'Same goal as an order read, via the AI path',     'POST /api/orders/nl-lookup'],
  ['B',  'Net-new capability, no non-AI equivalent',        'POST /api/v1/assist'],
  ['C0', 'Telemetry divergence, deterministic rule',        'iot-ingest → ERP write'],
  ['C1', 'Same divergence, resolved by a RAG decision',     'iot-ingest → llm-gateway'],
];

loaders.overview = async () => {
  $('#classTable').innerHTML = CLASSES.map(([c, d, p]) => `
    <tr><td><span class="tag ${c === 'A' ? 'mute' : 'ok'}">${esc(c)}</span></td>
        <td class="dim">${esc(d)}</td><td><samp>${esc(p)}</samp></td>
        <td class="num"><span class="micro dim">${c === 'C0' || c === 'C1' ? 'MACHINE' : 'CONSOLE'}</span></td></tr>`).join('');

  try {
    const stock = await api('/stock');
    $('#ovGw').textContent = 'UP';
    $('#ovSku').textContent = int(stock.length);
    $('#ovLow').textContent = int(stock.filter(s => s.lowStock).length);
  } catch { $('#ovGw').textContent = 'DOWN'; }

  try { $('#ovOrders').textContent = int((await api('/orders')).length); }
  catch { $('#ovOrders').textContent = '—'; }
};

/* ---- 02 stock ----------------------------------------------------------- */

loaders.stock = async () => {
  const tb = $('#stockTable');
  try {
    const rows = await api('/stock');
    tb.innerHTML = rows.length ? rows.map(s => `
      <tr>
        <td><b>${esc(s.sku)}</b></td>
        <td class="dim">${esc(s.warehouse)}</td>
        <td class="num">${int(s.quantity)}</td>
        <td class="num ${s.reserved ? 'hot' : 'dim'}">${int(s.reserved)}</td>
        <td class="num">${int(s.available)}</td>
        <td>${s.lowStock ? '<span class="tag warn">LOW</span>' : '<span class="tag mute">OK</span>'}</td>
      </tr>`).join('') : '<tr><td colspan="6" class="empty">No stock lines</td></tr>';
  } catch (ex) {
    tb.innerHTML = `<tr><td colspan="6" class="empty hot">// ${esc(ex.message)}</td></tr>`;
  }
};

/* ---- 03 orders ---------------------------------------------------------- */

const TERMINAL = ['DELIVERED', 'CANCELLED'];

loaders.orders = async () => {
  const tb = $('#orderTable');
  try {
    const rows = await api('/orders');
    tb.innerHTML = rows.length ? rows.slice().reverse().map(o => {
      const done = TERMINAL.includes(o.status);
      return `<tr>
        <td><b>#${esc(o.id)}</b></td>
        <td class="dim">${esc(o.customerId)}</td>
        <td><span class="tag ${o.status === 'CANCELLED' ? 'warn' : done ? 'mute' : 'ok'}">${esc(o.status)}</span></td>
        <td class="num">${num(o.total)}</td>
        <td class="dim">${esc(String(o.createdAt || '').slice(0, 19).replace('T', ' '))}</td>
        <td class="num">
          <button class="btn sm" data-adv="${esc(o.id)}" ${done ? 'disabled' : ''}>ADVANCE</button>
          <button class="btn sm danger" data-cancel="${esc(o.id)}" ${done ? 'disabled' : ''}>CANCEL</button>
        </td></tr>`;
    }).join('') : '<tr><td colspan="6" class="empty">No orders</td></tr>';
  } catch (ex) {
    tb.innerHTML = `<tr><td colspan="6" class="empty hot">// ${esc(ex.message)}</td></tr>`;
  }
};

// Delegated so the handlers survive every table re-render.
$('#orderTable').addEventListener('click', async e => {
  const adv = e.target.closest('[data-adv]'), can = e.target.closest('[data-cancel]');
  if (!adv && !can) return;
  const id = (adv || can).dataset.adv || (adv || can).dataset.cancel;
  (adv || can).disabled = true;
  try { await api(`/orders/${id}/${adv ? 'advance' : 'cancel'}`, { method: 'POST' }); }
  catch (ex) { alert(`// ${ex.status}: ${ex.message}`); }
  loaders.orders();
});

/* ---- 04 ledger ---------------------------------------------------------- */

async function loadPosition(sku) {
  const note = $('#ledgerNote');
  try {
    const p = await api(`/stock/${encodeURIComponent(sku)}/position`);
    $('#posAvail').textContent = num(p.available, 3);
    $('#posBreak').textContent =
      `on hand ${num(p.onHand, 3)} / reserved ${num(p.reserved, 3)} / unavailable ${num(p.unavailable, 3)} ${p.uom || ''}`;
    note.textContent = 'ERP_DEPTH=full · plant ' + (p.plant || '—');
  } catch (ex) {
    $('#posAvail').textContent = '—';
    // 501 is the honest answer under ERP_DEPTH=thin: there is no segment model to
    // aggregate. Showing zeroes would read as "no stock" rather than "not enabled".
    if (ex.status === 501)      { $('#posBreak').textContent = 'Segment model disabled'; note.textContent = '// ERP_DEPTH=thin — set full to enable'; }
    else if (ex.status === 404) { $('#posBreak').textContent = 'Endpoint absent';        note.textContent = '// deployed build predates Phase 5'; }
    else                        { $('#posBreak').textContent = ex.message;               note.textContent = '// ' + ex.status; }
  }
}

async function loadSegments(sku) {
  const tb = $('#segTable');
  try {
    const rows = await api(`/stock/${encodeURIComponent(sku)}/segments`);
    tb.innerHTML = rows.length ? rows.map(s => `
      <tr>
        <td><b>${esc(s.sku)}</b></td>
        <td class="dim">${esc(s.bin)}</td>
        <td>${s.batch ? esc(s.batch) : '<span class="dim">—</span>'}</td>
        <td><span class="tag ${s.stockType === 'UNRESTRICTED' ? 'ok' : 'warn'}">${esc(s.stockType)}</span></td>
        <td class="num">${num(s.onHand, 3)}</td>
        <td class="num dim">${num(s.reserved, 3)}</td>
        <td class="num">${num(s.available, 3)}</td>
      </tr>`).join('') : '<tr><td colspan="7" class="empty">No segments — nothing posted for this SKU</td></tr>';
  } catch (ex) {
    tb.innerHTML = `<tr><td colspan="7" class="empty hot">// ${esc(ex.status === 404 ? 'ledger endpoints absent in the deployed build' : ex.message)}</td></tr>`;
  }
}

const ledgerRefresh = () => { const s = $('#ledgerSku').value.trim(); if (s) { loadPosition(s); loadSegments(s); } };
loaders.ledger = ledgerRefresh;
$('#ledgerGo').addEventListener('click', ledgerRefresh);

$('#mvPost').addEventListener('click', async () => {
  const err = $('#mvErr'); err.textContent = '';
  const reason = $('#mvReason').value.trim();
  const body = {
    movementType: Number($('#mvType').value),
    sourceClass: 'MANUAL',
    createdBy: state.user || 'console',
    lines: [{ sku: $('#mvSku').value.trim(), quantity: Number($('#mvQty').value), uom: 'EA', indicator: 'DEBIT' }],
  };
  // 701 is a surplus (debit), 702 a loss (credit); 201 issues stock out.
  if (body.movementType === 702 || body.movementType === 201) body.lines[0].indicator = 'CREDIT';
  if (reason) body.reason = reason;

  try {
    const doc = await api('/stock/movements', { method: 'POST', body });
    err.innerHTML = `<span class="dim">// posted ${esc(doc.number)}</span>`;
    $('#ledgerSku').value = body.lines[0].sku;
    ledgerRefresh();
  } catch (ex) {
    // 422 is a refused document — unbalanced, wrong direction, or a missing reason.
    err.textContent = `// ${ex.status}: ${ex.message || 'document refused'}`;
  }
});

/* ---- 05 cold chain ------------------------------------------------------ */

function ccLog(who, text, isErr) {
  const log = $('#ccLog');
  if (log.querySelector('.empty')) log.innerHTML = '';
  const div = document.createElement('div');
  div.className = 'line';
  div.innerHTML = `<span class="who">${esc(who)}</span><span class="txt ${isErr ? 'err' : ''}">${esc(text)}</span>`;
  log.prepend(div);
}

loaders.coldchain = async () => {
  const tb = $('#batchTable'), sku = $('#ccSku').value.trim();
  try {
    const rows = await api(`/batches?sku=${encodeURIComponent(sku)}`);
    tb.innerHTML = rows.length ? rows.map(b => `
      <tr>
        <td><b>${esc(b.number)}</b></td>
        <td class="dim">${esc(b.sku)}</td>
        <td>${esc(b.expiresOn)}</td>
        <td><span class="tag ${b.status === 'UNRESTRICTED' ? 'ok' : 'warn'}">${esc(b.status)}</span></td>
        <td class="dim">${b.restrictionReason ? esc(b.restrictionReason) : '—'}</td>
        <td class="num">
          <button class="btn sm" data-assess="${esc(b.number)}">ASSESS</button>
          <button class="btn sm" data-release="${esc(b.number)}" ${b.status === 'QUARANTINED' ? '' : 'disabled'}>RELEASE</button>
        </td></tr>`).join('') : '<tr><td colspan="6" class="empty">No batches for this SKU</td></tr>';
  } catch (ex) {
    tb.innerHTML = `<tr><td colspan="6" class="empty hot">// ${esc(ex.status === 404 ? 'batch endpoints absent in the deployed build' : ex.message)}</td></tr>`;
  }
};

$('#batchTable').addEventListener('click', async e => {
  const a = e.target.closest('[data-assess]'), r = e.target.closest('[data-release]');
  if (!a && !r) return;
  const n = a ? a.dataset.assess : r.dataset.release;
  (a || r).disabled = true;
  try {
    const out = await api(`/batches/${encodeURIComponent(n)}/${a ? 'assess' : 'release'}`,
      { method: 'POST', body: { by: state.user || 'console' } });
    const exposure = out.accumulatedDegreeMinutes !== null && out.accumulatedDegreeMinutes !== undefined
      ? ` · ${num(out.accumulatedDegreeMinutes)} of ${num(out.budgetDegreeMinutes)} °C·min used`
      : '';
    ccLog(n, `${out.action}${exposure}${out.document ? ' · doc ' + out.document : ''}`);
  } catch (ex) {
    ccLog(n, `${ex.status}: ${ex.message || 'refused'}`, true);
  }
  loaders.coldchain();
});

/* ---- 06 assist ---------------------------------------------------------- */

function assistLog(who, text, isErr) {
  const log = $('#assistLog');
  if (log.querySelector('.empty')) log.innerHTML = '';
  const div = document.createElement('div');
  div.className = 'line';
  div.innerHTML = `<span class="who">${esc(who)}</span><span class="txt ${isErr ? 'err' : ''}">${esc(text)}</span>`;
  log.append(div);
  log.scrollTop = log.scrollHeight;
}

function setMode(m) {
  state.assistMode = m;
  $('#modeB').className = 'btn sm' + (m === 'B' ? ' primary' : '');
  $('#modeA').className = 'btn sm' + (m === 'A' ? ' primary' : '');
  $('#assistMode').textContent = m === 'B'
    ? 'MODE / CLASS B — POST /api/v1/assist'
    : "MODE / CLASS A′ — POST /api/orders/nl-lookup";
  $('#assistIn').placeholder = m === 'B'
    ? 'What is the return policy for opened electronics?'
    : 'What is the status of order 1?';
}
$('#modeB').addEventListener('click', () => setMode('B'));
$('#modeA').addEventListener('click', () => setMode('A'));

async function sendAssist() {
  const input = $('#assistIn'), q = input.value.trim();
  if (!q) return;
  assistLog('operator', q);
  input.value = '';
  $('#assistGo').disabled = true;

  try {
    if (state.assistMode === 'B') {
      const r = await api('/v1/assist', { method: 'POST', body: { query: q } });
      // A degraded answer is a legitimate outcome under fail_open, not a failure — but
      // it must be shown as degraded rather than passed off as a normal answer.
      if (r.degraded) assistLog('class b', `[DEGRADED] ${r.reason || 'AI layer unavailable'}`, true);
      else {
        assistLog('class b', r.answer || '(empty answer)');
        if (Array.isArray(r.sources) && r.sources.length) {
          assistLog('sources', r.sources.map(s => s.title || s.id || s).join(' · '));
        }
      }
    } else {
      const r = await api('/orders/nl-lookup', { method: 'POST', body: { query: q } });
      if (r.degraded) assistLog('class a′', `[DEGRADED] ${r.hint || 'extraction unavailable'}`, true);
      else {
        const o = r.order || {};
        assistLog('class a′', `${r.answer || ''}`.trim() || '(no answer text)');
        if (o.id !== undefined) assistLog('resolved', `order #${o.id} · ${o.status} · total ${num(o.total)}`);
      }
    }
  } catch (ex) {
    // 503 is fail_closed refusing to answer rather than guessing — a designed outcome.
    assistLog('error', `${ex.status}: ${ex.message || (ex.status === 503 ? 'AI layer unavailable (fail_closed)' : 'request failed')}`, true);
  }
  $('#assistGo').disabled = false;
  input.focus();
}

$('#assistGo').addEventListener('click', sendAssist);
$('#assistIn').addEventListener('keydown', e => { if (e.key === 'Enter') sendAssist(); });

/* ---- boot --------------------------------------------------------------- */

setMode('B');
if (state.token) signedIn(state.user || 'operator'); else $('#shell').classList.add('hidden');
