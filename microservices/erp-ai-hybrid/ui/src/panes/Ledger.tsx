import { useState } from 'react';
import { api, errorText, isApiError } from '@/api/client';
import type {
  CountDocument, Indicator, MaterialDocument, MovementRequest, StockMovement, StockPosition,
  StockSegment,
} from '@/api/types';
import { useAuth } from '@/auth/AuthContext';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Field, MessageBar, PageHeader, Select, TextInput, Tile,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal, timestamp } from '@/lib/format';

/** The movement types the console offers. Direction is a property of the type, not a
 *  choice the operator makes — 201 issues stock out and 702 books a counting loss, so
 *  both credit the segment; the rest debit it. */
const MOVEMENTS: Array<{ code: number; label: string; indicator: Indicator }> = [
  { code: 561, label: '561 — Initial entry', indicator: 'DEBIT' },
  { code: 101, label: '101 — Goods receipt', indicator: 'DEBIT' },
  { code: 201, label: '201 — Goods issue', indicator: 'CREDIT' },
  { code: 701, label: '701 — Physical inventory surplus', indicator: 'DEBIT' },
  { code: 702, label: '702 — Physical inventory loss', indicator: 'CREDIT' },
];

const SEGMENT_COLUMNS: Column<StockSegment>[] = [
  { key: 'sku', header: 'SKU', emphasis: true, render: (s) => s.sku },
  { key: 'bin', header: 'Bin', render: (s) => <span className="mono">{s.bin}</span> },
  { key: 'batch', header: 'Batch', render: (s) => s.batch ?? <span className="muted">—</span> },
  {
    key: 'type',
    header: 'Condition',
    render: (s) => <Badge tone={s.stockType === 'UNRESTRICTED' ? 'ok' : 'warn'}>{s.stockType.replace('_', ' ')}</Badge>,
  },
  { key: 'onHand', header: 'On hand', align: 'right', render: (s) => decimal(s.onHand, 3) },
  { key: 'reserved', header: 'Reserved', align: 'right', render: (s) => <span className="muted">{decimal(s.reserved, 3)}</span> },
  { key: 'available', header: 'Available', align: 'right', render: (s) => decimal(s.available, 3) },
];

/** The flat movement log. It predates the Phase-5 document model and survives
 *  ERP_DEPTH=thin, which is exactly why it is shown next to the segments: when the
 *  segment tables answer 501, this one still says what happened to the SKU. */
const HISTORY_COLUMNS: Column<StockMovement>[] = [
  { key: 'at', header: 'When', render: (m) => <span className="mono muted">{timestamp(m.at)}</span> },
  { key: 'type', header: 'Type', emphasis: true, render: (m) => m.type },
  { key: 'quantity', header: 'Quantity', align: 'right', render: (m) => count(m.quantity) },
  { key: 'ref', header: 'Reference', render: (m) => <span className="mono">{m.refId ?? '—'}</span> },
];

interface PostedDocument {
  number: string;
  movementType: number;
  /** Set when this document was itself posted to undo another one. */
  reversalOf: string | null;
  reversedBy: string | null;
  summary: string;
}

export function Ledger() {
  const { user } = useAuth();
  const [sku, setSku] = useState('SKU-100');
  const [query, setQuery] = useState('SKU-100');

  const position = useResource<StockPosition>(() => api(`/stock/${encodeURIComponent(query)}/position`), [query]);
  const segments = useResource<StockSegment[]>(() => api(`/stock/${encodeURIComponent(query)}/segments`), [query]);
  const history = useResource<StockMovement[]>(() => api(`/stock/${encodeURIComponent(query)}/ledger`), [query]);

  const [movement, setMovement] = useState(561);
  const [postSku, setPostSku] = useState('SKU-100');
  const [quantity, setQuantity] = useState('10');
  const [reason, setReason] = useState('');
  const [posting, setPosting] = useState(false);
  const [result, setResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);
  const [documents, setDocuments] = useState<PostedDocument[]>([]);
  const [reversing, setReversing] = useState<string | null>(null);

  const [countSku, setCountSku] = useState('SKU-100');
  const [counted, setCounted] = useState('0');
  const [countReason, setCountReason] = useState('PHYSICAL-INVENTORY');
  const [counting, setCounting] = useState(false);
  const [countResult, setCountResult] = useState<CountDocument | null>(null);
  const [countError, setCountError] = useState<string | null>(null);

  function reloadAll() {
    position.reload();
    segments.reload();
    history.reload();
  }

  function runQuery() {
    setQuery(sku.trim());
    reloadAll();
  }

  function look(at: string) {
    setSku(at);
    setQuery(at);
  }

  const describe = (doc: MaterialDocument) =>
    doc.lines
      .map((l) => `${l.indicator === 'DEBIT' ? '+' : '−'}${decimal(l.quantity, 3)} ${l.uom} ${l.sku}`)
      .join(' · ');

  async function post() {
    setPosting(true);
    setResult(null);
    const selected = MOVEMENTS.find((m) => m.code === movement);
    const body: MovementRequest = {
      movementType: movement,
      sourceClass: 'MANUAL',
      createdBy: user ?? 'console',
      lines: [{ sku: postSku.trim(), quantity: Number(quantity), uom: 'EA', indicator: selected?.indicator ?? 'DEBIT' }],
    };
    if (reason.trim()) body.reason = reason.trim();

    try {
      const doc = await api<MaterialDocument>('/stock/movements', { method: 'POST', body });
      setResult({ tone: 'ok', text: `Posted material document ${doc.number}.` });
      setDocuments((current) => [
        { number: doc.number, movementType: doc.movementType, reversalOf: doc.reversalOf, reversedBy: null, summary: describe(doc) },
        ...current,
      ].slice(0, 50));
      look(body.lines[0]!.sku);
      reloadAll();
    } catch (ex) {
      // 422 is a refused document — unbalanced, wrong direction, or a missing reason.
      setResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setPosting(false);
    }
  }

  /**
   * A posted document is never edited or deleted; it is answered by an equal and opposite
   * one, and both stay on the record. That is the whole reason quantity is a projection
   * here rather than a column somebody can set.
   */
  async function reverse(number: string) {
    setReversing(number);
    setResult(null);
    try {
      const doc = await api<MaterialDocument>(`/stock/movements/${encodeURIComponent(number)}/reverse`, {
        method: 'POST',
        body: { by: user ?? 'console' },
      });
      setResult({ tone: 'ok', text: `${doc.number} reverses ${number}. Both documents remain on the ledger.` });
      setDocuments((current) => [
        { number: doc.number, movementType: doc.movementType, reversalOf: doc.reversalOf ?? number, reversedBy: null, summary: describe(doc) },
        ...current.map((d) => (d.number === number ? { ...d, reversedBy: doc.number } : d)),
      ].slice(0, 50));
      reloadAll();
    } catch (ex) {
      setResult({ tone: 'bad', text: `${number} could not be reversed: ${errorText(ex)}` });
    } finally {
      setReversing(null);
    }
  }

  /**
   * A recount, with the observation recorded in the same call. The difference is posted
   * as its own document rather than as an adjustment to the balance — a count that finds
   * nothing missing still leaves a record that it was taken.
   */
  async function runCount() {
    setCounting(true);
    setCountResult(null);
    setCountError(null);
    try {
      const doc = await api<CountDocument>('/stock/counts', {
        method: 'POST',
        body: {
          sku: countSku.trim(),
          counted: Number(counted),
          reason: countReason.trim() || 'PHYSICAL-INVENTORY',
          sourceClass: 'MANUAL',
          by: user ?? 'console',
        },
      });
      setCountResult(doc);
      look(countSku.trim());
      reloadAll();
    } catch (ex) {
      setCountError(errorText(ex));
    } finally {
      setCounting(false);
    }
  }

  /** Absence has causes worth distinguishing, so it is named rather than shown as zero. */
  const positionNote = (() => {
    if (!position.error) return null;
    if (isApiError(position.error) && position.error.status === 501) {
      return { tone: 'warn' as const, text: 'The segment model is disabled. This build is running ERP_DEPTH=thin — set it to full to enable positions, segments and counts. The movement history below is unaffected.' };
    }
    if (isApiError(position.error) && position.error.status === 404) {
      return { tone: 'warn' as const, text: 'The deployed build predates Phase 5, so the ledger endpoints are not present.' };
    }
    return { tone: 'bad' as const, text: errorText(position.error) };
  })();

  return (
    <>
      <PageHeader title="Material ledger" />

      <CommandBar>
        <Button icon="refresh" onClick={runQuery} busy={position.loading || segments.loading || history.loading}>
          Refresh
        </Button>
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
        <Button icon="search" onClick={runQuery}>Query</Button>
      </CommandBar>

      {positionNote && <MessageBar tone={positionNote.tone}>{positionNote.text}</MessageBar>}

      <div className="tiles">
        <Tile
          label={`Available · ${query}`}
          value={position.data ? decimal(position.data.available, 3) : '—'}
          hint={position.data
            ? `On hand ${decimal(position.data.onHand, 3)} · reserved ${decimal(position.data.reserved, 3)} · unavailable ${decimal(position.data.unavailable, 3)} ${position.data.uom}`
            : 'No position'}
          tone={position.data ? 'ok' : 'warn'}
        />
        <Tile
          label="Depth"
          value={position.data ? 'Full' : 'Unavailable'}
          hint={position.data ? `Plant ${position.data.plant}` : 'ERP_DEPTH governs this pane'}
        />
        <Tile
          label="Movements"
          value={count(history.data?.length)}
          hint={`Recorded against ${query}`}
        />
      </div>

      <div className="grid-2">
        <Card title="Post a goods movement" subtitle="Movement types 561 / 101 / 201 / 701 / 702">
          {result && <MessageBar tone={result.tone}>{result.text}</MessageBar>}
          <div className="formrow">
            <Field label="Movement type">
              <Select value={movement} onChange={(e) => setMovement(Number(e.target.value))}>
                {MOVEMENTS.map((m) => <option key={m.code} value={m.code}>{m.label}</option>)}
              </Select>
            </Field>
            <Field label="SKU">
              <TextInput value={postSku} onChange={(e) => setPostSku(e.target.value)} />
            </Field>
            <Field label="Quantity">
              <TextInput type="number" min="0.001" step="0.001" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </Field>
            <Field label="Reason" hint="Required for 350 / 551 / 70x">
              <TextInput value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional" />
            </Field>
            <Button
              variant="primary"
              onClick={post}
              busy={posting}
              disabled={!postSku.trim() || !(Number(quantity) > 0)}
            >
              Post document
            </Button>
          </div>
        </Card>

        {/* The difference is what gets posted, not the count itself. */}
        <Card title="Physical inventory count" subtitle="POST /api/stock/counts">
          {countError && <MessageBar tone="bad">{countError}</MessageBar>}
          {countResult && (
            <MessageBar tone={countResult.variance ? 'warn' : 'ok'}>
              {countResult.number} · book {decimal(countResult.bookQuantity, 3)} {countResult.uom},
              counted {decimal(countResult.countedQuantity, 3)} —{' '}
              {countResult.variance
                ? <>variance {decimal(countResult.variance, 3)}, booked as {countResult.differenceDocument ?? 'no document'}</>
                : <>no variance. The count still stands on the record.</>}
            </MessageBar>
          )}
          <div className="formrow">
            <Field label="SKU">
              <TextInput value={countSku} onChange={(e) => setCountSku(e.target.value)} />
            </Field>
            <Field label="Counted quantity" hint="What is physically on the shelf">
              <TextInput type="number" min="0" step="0.001" value={counted} onChange={(e) => setCounted(e.target.value)} />
            </Field>
            <Field label="Reason">
              <TextInput value={countReason} onChange={(e) => setCountReason(e.target.value)} />
            </Field>
            <Button
              icon="count"
              onClick={runCount}
              busy={counting}
              disabled={!countSku.trim() || !(Number(counted) >= 0)}
            >
              Record count
            </Button>
          </div>
        </Card>
      </div>

      {/* Reversal is the only way back: the console offers no edit and no delete. */}
      <Card title="Documents posted this session" flush>
        <div className="log">
          {documents.length === 0
            ? <div className="log__empty">Nothing posted yet. A document posted here can be reversed here.</div>
            : documents.map((d) => (
              <div className="log__row log__row--action" key={d.number}>
                <div className="log__who mono">{d.number}</div>
                <div className="log__text">
                  <span className="muted">{d.movementType}</span> · {d.summary}
                  {d.reversalOf && <> · <span className="muted">reverses {d.reversalOf}</span></>}
                  {d.reversedBy && <> · <Badge tone="warn" dot={false}>reversed by {d.reversedBy}</Badge></>}
                </div>
                <div className="grid__actions">
                  <Button
                    size="sm"
                    icon="undo"
                    disabled={!!d.reversedBy || !!d.reversalOf || reversing === d.number}
                    title={d.reversalOf ? 'A reversal is not itself reversed' : d.reversedBy ? `Already reversed by ${d.reversedBy}` : 'Post the opposite document'}
                    onClick={() => reverse(d.number)}
                  >
                    Reverse
                  </Button>
                </div>
              </div>
            ))}
        </div>
      </Card>

      <div className="grid-2">
        <Card title="Segments" subtitle="Bin · batch · condition" flush>
          <DataGrid
            capped
            columns={SEGMENT_COLUMNS}
            rows={segments.data}
            loading={segments.loading}
            error={segments.error}
            getKey={(s, i) => `${s.sku}/${s.bin}/${s.batch ?? ''}/${i}`}
            empty={`Nothing has been posted for ${query}`}
            explainError={(e) =>
              e.status === 404 ? 'The ledger endpoints are absent in the deployed build.'
              : e.status === 501 ? 'The segment model is disabled under ERP_DEPTH=thin.'
              : undefined}
          />
        </Card>

        <Card title="Movement history" subtitle={`${query} · newest first`} flush>
          {/* No sort here: inventory-service already answers newest-first
              (findBySkuOrderByAtDesc), and reversing it locally silently produced the
              opposite of what this card says it shows. */}
          <DataGrid
            capped
            columns={HISTORY_COLUMNS}
            rows={history.data}
            loading={history.loading}
            error={history.error}
            getKey={(m) => String(m.id)}
            empty={`No movements recorded against ${query}`}
          />
        </Card>
      </div>
    </>
  );
}
