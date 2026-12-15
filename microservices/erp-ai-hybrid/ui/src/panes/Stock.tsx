import { useState } from 'react';
import { api, errorText } from '@/api/client';
import type { Reservation, StockLine } from '@/api/types';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Facts, Field, MessageBar, Meter, PageHeader, TextInput, Tile,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, timestamp } from '@/lib/format';

export function Stock() {
  const stock = useResource<StockLine[]>(() => api('/stock'));

  const [sku, setSku] = useState('');
  const [quantity, setQuantity] = useState('0');
  const [warehouse, setWarehouse] = useState('MAIN');
  const [threshold, setThreshold] = useState('1000');
  const [saving, setSaving] = useState(false);
  const [saveResult, setSaveResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  const [reservationId, setReservationId] = useState('');
  const [looking, setLooking] = useState(false);
  const [reservation, setReservation] = useState<Reservation | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);

  /** An upsert that *sets* on-hand rather than adding to it — this is the flat contract
   *  the seed script uses to establish a starting position, not a goods movement. Under
   *  ERP_DEPTH=full the ledger records the correction as a document of its own. */
  async function save() {
    setSaving(true);
    setSaveResult(null);
    try {
      const line = await api<StockLine>('/stock', {
        method: 'POST',
        body: {
          sku: sku.trim(),
          quantity: Number(quantity),
          warehouse: warehouse.trim() || null,
          reorderThreshold: threshold === '' ? null : Number(threshold),
        },
      });
      setSaveResult({
        tone: 'ok',
        text: `${line.sku} set to ${count(line.quantity)} on hand in ${line.warehouse} — ${count(line.available)} available.`,
      });
      stock.reload();
    } catch (ex) {
      setSaveResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setSaving(false);
    }
  }

  async function lookup() {
    setLooking(true);
    setReservation(null);
    setLookupError(null);
    try {
      setReservation(await api<Reservation>(`/stock/reservations/${encodeURIComponent(reservationId)}`));
    } catch (ex) {
      setLookupError(errorText(ex));
    } finally {
      setLooking(false);
    }
  }

  const columns: Column<StockLine>[] = [
    { key: 'sku', header: 'SKU', emphasis: true, render: (s) => s.sku },
    { key: 'warehouse', header: 'Warehouse', render: (s) => s.warehouse },
    { key: 'onHand', header: 'On hand', align: 'right', render: (s) => count(s.quantity) },
    {
      key: 'reserved',
      header: 'Reserved',
      align: 'right',
      render: (s) => (
        <div className="cell-meter">
          <span className={s.reserved ? undefined : 'muted'}>{count(s.reserved)}</span>
          <Meter value={s.reserved} max={s.quantity} label={`Share of ${s.sku} held`} />
        </div>
      ),
    },
    { key: 'available', header: 'Available', align: 'right', render: (s) => count(s.available) },
    {
      key: 'threshold',
      header: 'Reorder at',
      align: 'right',
      render: (s) => <span className="muted">{count(s.reorderThreshold)}</span>,
    },
    {
      key: 'flag',
      header: 'Status',
      render: (s) => (s.lowStock ? <Badge tone="warn">Low</Badge> : <Badge tone="ok">OK</Badge>),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (s) => (
        <div className="grid__actions">
          <Button
            size="sm"
            onClick={() => {
              setSku(s.sku);
              setQuantity(String(s.quantity));
              setWarehouse(s.warehouse);
              setThreshold(String(s.reorderThreshold));
              setSaveResult(null);
            }}
          >
            Set
          </Button>
        </div>
      ),
    },
  ];

  const rows = stock.data;
  const held = rows?.reduce((sum, s) => sum + s.reserved, 0) ?? 0;
  const low = rows?.filter((s) => s.lowStock).length ?? 0;

  return (
    <>
      <PageHeader title="Stock" />

      <CommandBar>
        <Button icon="refresh" onClick={stock.reload} busy={stock.loading}>Refresh</Button>
      </CommandBar>

      <div className="tiles">
        <Tile label="Stock lines" value={count(rows?.length)} hint="Distinct SKUs" />
        <Tile label="Units held" value={count(held)} hint="Promised but not yet shipped" />
        <Tile
          label="Low stock"
          value={count(low)}
          hint="At or below reorder point"
          tone={low > 0 ? 'warn' : 'ok'}
        />
      </div>

      <div className="grid-2">
        <Card title="Set a stock line" subtitle="POST /api/stock">
          {saveResult && <MessageBar tone={saveResult.tone}>{saveResult.text}</MessageBar>}
          <div className="formrow">
            <Field label="SKU">
              <TextInput value={sku} onChange={(e) => setSku(e.target.value)} placeholder="SKU-100" />
            </Field>
            <Field label="On hand" hint="Replaces the current figure">
              <TextInput type="number" min="0" step="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </Field>
            <Field label="Warehouse">
              <TextInput value={warehouse} onChange={(e) => setWarehouse(e.target.value)} />
            </Field>
            <Field label="Reorder at">
              <TextInput type="number" min="0" step="1" value={threshold} onChange={(e) => setThreshold(e.target.value)} />
            </Field>
            <Button
              variant="primary"
              onClick={save}
              busy={saving}
              disabled={!sku.trim() || !(Number(quantity) >= 0)}
            >
              Set line
            </Button>
          </div>
        </Card>

        {/* The id to paste here is the one each order line carries on the Orders pane. */}
        <Card title="Inspect a hold" subtitle="GET /api/stock/reservations/{id}">
          {lookupError && <MessageBar tone="bad">{lookupError}</MessageBar>}
          <div className="formrow">
            <Field label="Reservation id" hint="Shown against each line on the Orders pane">
              <TextInput
                type="number" min="1" step="1"
                value={reservationId}
                onChange={(e) => setReservationId(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && reservationId) void lookup(); }}
              />
            </Field>
            <Button icon="search" onClick={lookup} busy={looking} disabled={!reservationId}>Look up</Button>
          </div>

          {reservation && (
            <Facts
              items={[
                { label: 'SKU', value: reservation.sku },
                { label: 'Quantity', value: count(reservation.quantity) },
                {
                  label: 'Status',
                  value: (
                    <Badge tone={reservation.status === 'HELD' ? 'warn' : reservation.status === 'COMMITTED' ? 'ok' : 'neutral'}>
                      {reservation.status}
                    </Badge>
                  ),
                },
                { label: 'Order', value: reservation.orderId ?? '—' },
                { label: 'Held since', value: <span className="mono">{timestamp(reservation.createdAt)}</span> },
                // The sweeper releases anything past this. A hold that outlives its order
                // is stock nobody can sell and nobody is buying.
                { label: 'Expires', value: <span className="mono">{timestamp(reservation.expiresAt)}</span> },
              ]}
            />
          )}
        </Card>
      </div>

      <Card title="Stock positions" subtitle={`${count(rows?.length ?? 0)} lines`} flush>
        <DataGrid
          columns={columns}
          rows={rows}
          loading={stock.loading}
          error={stock.error}
          getKey={(s) => `${s.sku}@${s.warehouse}`}
          empty="No stock lines"
        />
      </Card>
    </>
  );
}
