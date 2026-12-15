import { useState } from 'react';
import { api, errorText } from '@/api/client';
import type { Batch, ExposureAssessment } from '@/api/types';
import { useAuth } from '@/auth/AuthContext';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Field, MessageBar, PageHeader, TextInput,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal } from '@/lib/format';

interface LogEntry {
  id: number;
  batch: string;
  text: string;
  error: boolean;
}

let sequence = 0;

/** Today and a year out, as `YYYY-MM-DD`. Only used to prefill the create form. */
const isoDate = (offsetDays: number) =>
  new Date(Date.now() + offsetDays * 86_400_000).toISOString().slice(0, 10);

export function ColdChain() {
  const { user } = useAuth();
  const [sku, setSku] = useState('SKU-T01');
  const [query, setQuery] = useState('SKU-T01');
  const [pending, setPending] = useState<string | null>(null);
  const [log, setLog] = useState<LogEntry[]>([]);

  const [newSku, setNewSku] = useState('SKU-T01');
  const [newBatch, setNewBatch] = useState('');
  const [manufacturedOn, setManufacturedOn] = useState(() => isoDate(0));
  const [expiresOn, setExpiresOn] = useState(() => isoDate(365));
  const [creating, setCreating] = useState(false);
  const [createResult, setCreateResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  const [readingBatch, setReadingBatch] = useState('');
  const [celsius, setCelsius] = useState('8.0');
  const [recording, setRecording] = useState(false);
  const [readingResult, setReadingResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  const batches = useResource<Batch[]>(() => api(`/batches?sku=${encodeURIComponent(query)}`), [query]);

  const append = (batch: string, text: string, error = false) =>
    setLog((entries) => [{ id: ++sequence, batch, text, error }, ...entries].slice(0, 50));

  async function createBatch() {
    setCreating(true);
    setCreateResult(null);
    try {
      const created = await api<Batch>('/batches', {
        method: 'POST',
        body: {
          sku: newSku.trim(),
          batch: newBatch.trim(),
          manufacturedOn,
          expiresOn,
        },
      });
      setCreateResult({ tone: 'ok', text: `Created ${created.number} for ${created.sku}, expiring ${created.expiresOn}.` });
      setReadingBatch(created.number);
      setSku(created.sku);
      setQuery(created.sku);
      batches.reload();
    } catch (ex) {
      setCreateResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setCreating(false);
    }
  }

  /**
   * A probe sample. Held in memory by inventory-service — telemetry, not a
   * system-of-record fact — and it is what the assessment below integrates over. Without
   * a way to record one, every assessment on this pane would truthfully but uselessly
   * report a budget nothing had ever spent.
   */
  async function recordReading() {
    setRecording(true);
    setReadingResult(null);
    try {
      const out = await api<{ batch: string; readingsHeld: number }>(
        `/batches/${encodeURIComponent(readingBatch)}/readings`,
        { method: 'POST', body: { celsius: Number(celsius) } },
      );
      setReadingResult({
        tone: 'ok',
        text: `${decimal(Number(celsius))} °C recorded against ${out.batch} — ${count(out.readingsHeld)} reading(s) held. Assess the batch to spend the budget.`,
      });
    } catch (ex) {
      setReadingResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setRecording(false);
    }
  }

  async function act(batch: string, action: 'assess' | 'release') {
    setPending(batch);
    try {
      const out = await api<ExposureAssessment>(`/batches/${encodeURIComponent(batch)}/${action}`, {
        method: 'POST',
        body: { by: user ?? 'console' },
      });
      // Exposure is the whole point: the decision follows accumulated degree-minutes,
      // so the budget is reported alongside the verdict rather than just the verdict.
      const spend = out.accumulatedDegreeMinutes != null && out.budgetDegreeMinutes != null
        ? ` · ${decimal(out.accumulatedDegreeMinutes)} of ${decimal(out.budgetDegreeMinutes)} °C·min used`
        : '';
      append(batch, `${out.action}${spend}${out.document ? ` · document ${out.document}` : ''}`);
      batches.reload();
    } catch (ex) {
      append(batch, errorText(ex), true);
    } finally {
      setPending(null);
    }
  }

  const columns: Column<Batch>[] = [
    { key: 'number', header: 'Batch', emphasis: true, render: (b) => b.number },
    { key: 'sku', header: 'SKU', render: (b) => b.sku },
    { key: 'expires', header: 'Expires', render: (b) => <span className="mono">{b.expiresOn}</span> },
    {
      key: 'status',
      header: 'Status',
      render: (b) => <Badge tone={b.status === 'UNRESTRICTED' ? 'ok' : b.status === 'QUARANTINED' ? 'bad' : 'warn'}>{b.status}</Badge>,
    },
    { key: 'reason', header: 'Restriction', render: (b) => b.restrictionReason ?? <span className="muted">—</span> },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (b) => (
        <div className="grid__actions">
          <Button size="sm" onClick={() => { setReadingBatch(b.number); setReadingResult(null); }}>Reading</Button>
          <Button size="sm" disabled={pending === b.number} onClick={() => act(b.number, 'assess')}>Assess</Button>
          <Button
            size="sm"
            disabled={b.status !== 'QUARANTINED' || pending === b.number}
            onClick={() => act(b.number, 'release')}
          >
            Release
          </Button>
        </div>
      ),
    },
  ];

  function runQuery() {
    setQuery(sku.trim());
    batches.reload();
  }

  return (
    <>
      <PageHeader title="Cold chain" />

      <CommandBar>
        <Button icon="refresh" onClick={runQuery} busy={batches.loading}>Refresh</Button>
        <div className="commandbar__spacer" />
        <Field label="">
          <TextInput
            value={sku}
            onChange={(e) => setSku(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') runQuery(); }}
            aria-label="SKU"
            placeholder="SKU"
          />
        </Field>
        <Button icon="search" onClick={runQuery}>Load</Button>
      </CommandBar>

      <div className="grid-2">
        <Card title="Create a batch" subtitle="POST /api/batches">
          {createResult && <MessageBar tone={createResult.tone}>{createResult.text}</MessageBar>}
          <div className="formrow">
            <Field label="SKU">
              <TextInput value={newSku} onChange={(e) => setNewSku(e.target.value)} placeholder="SKU-T01" />
            </Field>
            <Field label="Batch number">
              <TextInput value={newBatch} onChange={(e) => setNewBatch(e.target.value)} placeholder="B-2026-001" />
            </Field>
            <Field label="Manufactured">
              <TextInput type="date" value={manufacturedOn} onChange={(e) => setManufacturedOn(e.target.value)} />
            </Field>
            <Field label="Expires" hint="Expiry alone can quarantine a batch">
              <TextInput type="date" value={expiresOn} onChange={(e) => setExpiresOn(e.target.value)} />
            </Field>
            <Button
              variant="primary"
              icon="plus"
              onClick={createBatch}
              busy={creating}
              disabled={!newSku.trim() || !newBatch.trim() || !manufacturedOn || !expiresOn}
            >
              Create batch
            </Button>
          </div>
        </Card>

        <Card title="Record a probe reading" subtitle="POST /api/batches/{n}/readings">
          {readingResult && <MessageBar tone={readingResult.tone}>{readingResult.text}</MessageBar>}
          <div className="formrow">
            <Field label="Batch" hint="Or press Reading on a row">
              <TextInput value={readingBatch} onChange={(e) => setReadingBatch(e.target.value)} placeholder="B-2026-001" />
            </Field>
            <Field label="Temperature °C">
              <TextInput
                type="number" step="0.1"
                value={celsius}
                onChange={(e) => setCelsius(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && readingBatch.trim()) void recordReading(); }}
              />
            </Field>
            <Button
              onClick={recordReading}
              busy={recording}
              disabled={!readingBatch.trim() || celsius === ''}
            >
              Record
            </Button>
          </div>
        </Card>
      </div>

      <Card title="Batches" subtitle={query} flush>
        <DataGrid
          columns={columns}
          rows={batches.data}
          loading={batches.loading}
          error={batches.error}
          getKey={(b) => b.number}
          empty={`No batches for ${query}`}
          explainError={(e) => (e.status === 404 ? 'The batch endpoints are absent in the deployed build.' : undefined)}
        />
      </Card>

      <Card title="Assessment log" subtitle="This session only" flush>
        <div className="log">
          {log.length === 0
            ? <div className="log__empty">No assessments yet. Assess a batch to see how much of its budget is spent.</div>
            : log.map((e) => (
              <div className="log__row" key={e.id}>
                <div className="log__who">{e.batch}</div>
                <div className={e.error ? 'log__text log__text--err' : 'log__text'}>{e.text}</div>
              </div>
            ))}
        </div>
      </Card>
    </>
  );
}
