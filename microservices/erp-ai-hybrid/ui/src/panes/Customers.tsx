import { useState } from 'react';
import { api, errorText } from '@/api/client';
import type { CreditDecision, Customer, CustomerStatus, Tier } from '@/api/types';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Field, MessageBar, Meter, PageHeader, Select, TextInput, Tile,
  type Tone,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal, percent } from '@/lib/format';

const TIERS: Tier[] = ['STANDARD', 'SILVER', 'GOLD'];

/** The tier badge earns its colour: the rate it implies is applied to every order the
 *  account places, so it is a property worth seeing at a glance rather than reading. */
const TIER_TONE: Record<Tier, Tone> = { STANDARD: 'neutral', SILVER: 'info', GOLD: 'warn' };

export function Customers() {
  const customers = useResource<Customer[]>(() => api('/customers'));

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [tier, setTier] = useState<Tier>('STANDARD');
  const [creditLimit, setCreditLimit] = useState('1000.00');
  const [registering, setRegistering] = useState(false);
  const [registerResult, setRegisterResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  const [checkId, setCheckId] = useState('');
  const [checkAmount, setCheckAmount] = useState('100.00');
  const [checking, setChecking] = useState(false);
  const [decision, setDecision] = useState<{ id: string; amount: string; result: CreditDecision } | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);

  const [pending, setPending] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function register() {
    setRegistering(true);
    setRegisterResult(null);
    try {
      const created = await api<Customer>('/customers', {
        method: 'POST',
        body: { name: name.trim(), email: email.trim(), tier, creditLimit: Number(creditLimit) },
      });
      setRegisterResult({ tone: 'ok', text: `Registered #${created.id} — ${created.name}, ${created.tier}.` });
      setName('');
      setEmail('');
      customers.reload();
    } catch (ex) {
      setRegisterResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setRegistering(false);
    }
  }

  /**
   * The same decision the place-order saga asks for, asked without placing anything.
   * A refusal here is the reason a Class-A order would come back 402, which is otherwise
   * only visible as a failed saga after the fact.
   */
  async function check() {
    setChecking(true);
    setDecision(null);
    setCheckError(null);
    try {
      const result = await api<CreditDecision>(`/customers/${encodeURIComponent(checkId)}/credit/check`, {
        method: 'POST',
        body: { amount: Number(checkAmount) },
      });
      setDecision({ id: checkId, amount: checkAmount, result });
    } catch (ex) {
      setCheckError(errorText(ex));
    } finally {
      setChecking(false);
    }
  }

  async function setStatus(customer: Customer, status: CustomerStatus) {
    setPending(customer.id);
    setActionError(null);
    try {
      await api(`/customers/${customer.id}/status`, { method: 'PATCH', body: { status } });
      customers.reload();
    } catch (ex) {
      setActionError(`Customer #${customer.id} could not be set to ${status}: ${errorText(ex)}`);
    } finally {
      setPending(null);
    }
  }

  const columns: Column<Customer>[] = [
    { key: 'id', header: 'ID', emphasis: true, render: (c) => `#${c.id}` },
    { key: 'name', header: 'Name', render: (c) => c.name },
    { key: 'email', header: 'Email', render: (c) => <span className="muted">{c.email || '—'}</span> },
    {
      key: 'tier',
      header: 'Tier',
      render: (c) => (
        <Badge tone={TIER_TONE[c.tier]} dot={false}>
          {c.tier} · {percent(c.discountRate)}
        </Badge>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (c) => <Badge tone={c.status === 'ACTIVE' ? 'ok' : 'bad'}>{c.status}</Badge>,
    },
    { key: 'limit', header: 'Credit limit', align: 'right', render: (c) => decimal(c.creditLimit) },
    {
      key: 'drawn',
      header: 'Drawn',
      align: 'right',
      render: (c) => (
        <div className="cell-meter">
          <span>{decimal(c.outstanding)}</span>
          <Meter value={c.outstanding} max={c.creditLimit} label={`Credit drawn by ${c.name}`} />
        </div>
      ),
    },
    { key: 'available', header: 'Available', align: 'right', render: (c) => decimal(c.availableCredit) },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (c) => (
        <div className="grid__actions">
          <Button size="sm" disabled={pending === c.id} onClick={() => setCheckId(String(c.id))}>
            Check credit
          </Button>
          {c.status === 'ACTIVE' ? (
            <Button size="sm" variant="danger" disabled={pending === c.id} onClick={() => setStatus(c, 'SUSPENDED')}>
              Suspend
            </Button>
          ) : (
            <Button size="sm" disabled={pending === c.id} onClick={() => setStatus(c, 'ACTIVE')}>
              Reactivate
            </Button>
          )}
        </div>
      ),
    },
  ];

  const rows = customers.data;
  const active = rows?.filter((c) => c.status === 'ACTIVE').length ?? 0;
  const extended = rows?.reduce((sum, c) => sum + c.creditLimit, 0) ?? 0;
  const drawn = rows?.reduce((sum, c) => sum + c.outstanding, 0) ?? 0;

  return (
    <>
      <PageHeader title="Customers" />

      <CommandBar>
        <Button icon="refresh" onClick={customers.reload} busy={customers.loading}>Refresh</Button>
      </CommandBar>

      {actionError && <MessageBar tone="bad">{actionError}</MessageBar>}

      <div className="tiles">
        <Tile label="Accounts" value={count(rows?.length)} hint="Registered customers" />
        <Tile
          label="Active"
          value={count(active)}
          hint={rows ? `${count(rows.length - active)} suspended` : 'Cannot place orders while suspended'}
          tone={rows && active < rows.length ? 'warn' : 'ok'}
        />
        <Tile label="Credit extended" value={decimal(extended)} hint="Sum of every credit line" />
        <Tile
          label="Credit drawn"
          value={decimal(drawn)}
          hint={extended > 0 ? `${percent(drawn / extended)} of the extended total` : 'No credit extended'}
        />
      </div>

      <div className="grid-2">
        <Card title="Register a customer" subtitle="POST /api/customers">
          {registerResult && <MessageBar tone={registerResult.tone}>{registerResult.text}</MessageBar>}
          <div className="formrow">
            <Field label="Name">
              <TextInput value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Logistics" />
            </Field>
            <Field label="Email">
              <TextInput type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="ops@example.com" />
            </Field>
            <Field label="Tier" hint="Sets the order discount">
              <Select value={tier} onChange={(e) => setTier(e.target.value as Tier)}>
                {TIERS.map((t) => <option key={t} value={t}>{t}</option>)}
              </Select>
            </Field>
            <Field label="Credit limit">
              <TextInput
                type="number" min="0" step="0.01"
                value={creditLimit}
                onChange={(e) => setCreditLimit(e.target.value)}
              />
            </Field>
            <Button
              variant="primary"
              icon="plus"
              onClick={register}
              busy={registering}
              disabled={!name.trim() || !(Number(creditLimit) >= 0)}
            >
              Register
            </Button>
          </div>
        </Card>

        {/* A dry run: it decides nothing and charges nothing. */}
        <Card title="Credit check" subtitle="POST /api/customers/{id}/credit/check">
          {checkError && <MessageBar tone="bad">{checkError}</MessageBar>}
          {decision && (
            <MessageBar tone={decision.result.approved ? 'ok' : 'warn'}>
              {decision.result.approved ? 'Approved' : 'Refused'} — customer #{decision.id} for{' '}
              {decimal(Number(decision.amount))}. {decision.result.reason}. Available{' '}
              {decimal(decision.result.availableCredit)} · tier discount {percent(decision.result.discountRate)}.
            </MessageBar>
          )}
          <div className="formrow">
            <Field label="Customer" hint="Or press Check credit on a row">
              <Select value={checkId} onChange={(e) => setCheckId(e.target.value)}>
                <option value="">Select…</option>
                {(rows ?? []).map((c) => (
                  <option key={c.id} value={c.id}>#{c.id} — {c.name}</option>
                ))}
              </Select>
            </Field>
            <Field label="Amount">
              <TextInput
                type="number" min="0" step="0.01"
                value={checkAmount}
                onChange={(e) => setCheckAmount(e.target.value)}
              />
            </Field>
            <Button
              onClick={check}
              busy={checking}
              disabled={!checkId || !(Number(checkAmount) > 0)}
            >
              Check
            </Button>
          </div>
        </Card>
      </div>

      <Card title="Accounts" subtitle={`${count(rows?.length ?? 0)} customers`} flush>
        <DataGrid
          columns={columns}
          rows={rows}
          loading={customers.loading}
          error={customers.error}
          getKey={(c) => String(c.id)}
          empty="No customers. Run make seed, or register one above."
        />
      </Card>
    </>
  );
}
