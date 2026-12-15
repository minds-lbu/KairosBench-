import { useState } from 'react';
import { api, errorText } from '@/api/client';
import type { Customer, Order, OrderStatus, Product } from '@/api/types';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Facts, Field, Icon, MessageBar, PageHeader, Select, TextInput,
  Tile, type Tone,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal, percent, timestamp } from '@/lib/format';

/** The forward pipeline, mirrored from the OrderStatus aggregate. Advancing is offered
 *  only where the domain would accept it, so the button says what will happen instead
 *  of finding out with a 409. */
const NEXT: Partial<Record<OrderStatus, OrderStatus>> = {
  CONFIRMED: 'PICKING',
  PICKING: 'PACKED',
  PACKED: 'SHIPPED',
  SHIPPED: 'DELIVERED',
};

/** Cancellation releases holds and refunds credit — but only up to the point where the
 *  stock has physically left. SHIPPED and DELIVERED are past it; the domain refuses, so
 *  the console must not offer. */
const cancellable = (s: OrderStatus) => s !== 'SHIPPED' && s !== 'DELIVERED' && s !== 'CANCELLED';

const STATUS_TONE: Partial<Record<OrderStatus, Tone>> = {
  CREATED: 'neutral',
  CONFIRMED: 'info',
  PICKING: 'info',
  PACKED: 'info',
  SHIPPED: 'warn',
  DELIVERED: 'ok',
  CANCELLED: 'bad',
};

interface LineDraft {
  sku: string;
  quantity: string;
}

export function Orders() {
  const orders = useResource<Order[]>(() => api('/orders'));
  // Reference data for the compose form. Both are allowed to fail: the form falls back
  // to free text, because being unable to list customers is not a reason to be unable
  // to place an order.
  const customers = useResource<Customer[]>(() => api('/customers'));
  const products = useResource<Product[]>(() => api('/products'));

  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);

  const [customerId, setCustomerId] = useState('1');
  const [lines, setLines] = useState<LineDraft[]>([{ sku: 'SKU-100', quantity: '1' }]);
  const [placing, setPlacing] = useState(false);
  const [placed, setPlaced] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  function setLine(index: number, patch: Partial<LineDraft>) {
    setLines((current) => current.map((l, i) => (i === index ? { ...l, ...patch } : l)));
  }

  /**
   * Class A. Every hop of the saga — customer, catalog, inventory, credit — runs behind
   * this one call, and a failure at any of them compensates the earlier ones rather than
   * leaving the order half-placed. Whatever comes back, including a refusal, is the
   * system's answer and is shown as such.
   */
  async function place() {
    setPlacing(true);
    setPlaced(null);
    try {
      const order = await api<Order>('/orders', {
        method: 'POST',
        body: {
          customerId: Number(customerId),
          lines: lines.map((l) => ({ sku: l.sku.trim(), quantity: Number(l.quantity) })),
        },
      });
      setPlaced({
        tone: 'ok',
        text: `Order #${order.id} placed — ${order.status}, ${count(order.lines?.length ?? 0)} line(s), total ${decimal(order.total)}.`,
      });
      setOpen(order.id);
      orders.reload();
    } catch (ex) {
      // 409 is a suspended customer, 402 an exhausted credit line, 409 from inventory an
      // oversell — all designed refusals of a saga that then undid itself.
      setPlaced({ tone: 'bad', text: `Order refused: ${errorText(ex)}` });
    } finally {
      setPlacing(false);
    }
  }

  async function act(id: number, action: 'advance' | 'cancel') {
    setPending(id);
    setError(null);
    try {
      await api(`/orders/${id}/${action}`, { method: 'POST' });
      orders.reload();
    } catch (ex) {
      // Refusing an illegal transition is the aggregate doing its job, so it is
      // reported as a refusal rather than thrown at the operator as a crash.
      setError(`Order #${id} could not ${action}: ${errorText(ex)}`);
    } finally {
      setPending(null);
    }
  }

  const columns: Column<Order>[] = [
    {
      key: 'expand',
      header: '',
      render: (o) => (
        <button
          className={open === o.id ? 'expander expander--on' : 'expander'}
          onClick={() => setOpen((current) => (current === o.id ? null : o.id))}
          aria-expanded={open === o.id}
          aria-label={open === o.id ? `Collapse order ${o.id}` : `Expand order ${o.id}`}
        >
          <Icon name="chevron" />
        </button>
      ),
    },
    { key: 'id', header: 'Order', emphasis: true, render: (o) => `#${o.id}` },
    {
      key: 'customer',
      header: 'Customer',
      render: (o) => {
        const c = customers.data?.find((x) => x.id === o.customerId);
        return c ? <>{c.name} <span className="muted">#{o.customerId}</span></> : <>#{count(o.customerId)}</>;
      },
    },
    {
      key: 'status',
      header: 'Status',
      render: (o) => <Badge tone={STATUS_TONE[o.status] ?? 'neutral'}>{o.status}</Badge>,
    },
    { key: 'lines', header: 'Lines', align: 'right', render: (o) => count(o.lines?.length ?? 0) },
    { key: 'total', header: 'Total', align: 'right', render: (o) => decimal(o.total) },
    { key: 'created', header: 'Created', render: (o) => <span className="muted mono">{timestamp(o.createdAt)}</span> },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (o) => {
        const next = NEXT[o.status];
        return (
          <div className="grid__actions">
            <Button
              size="sm"
              disabled={!next || pending === o.id}
              title={next === 'SHIPPED' ? 'Ships the order — commits the reservations, stock leaves' : next ? `Advance to ${next}` : 'No forward transition from here'}
              onClick={() => act(o.id, 'advance')}
            >
              {next ? `Advance → ${next}` : 'Advance'}
            </Button>
            <Button
              size="sm"
              variant="danger"
              disabled={!cancellable(o.status) || pending === o.id}
              title={cancellable(o.status) ? 'Releases the holds and refunds the credit line' : 'Too late to cancel — the stock has left'}
              onClick={() => act(o.id, 'cancel')}
            >
              Cancel
            </Button>
          </div>
        );
      },
    },
  ];

  // Newest first: an operations console is read from the most recent event backwards.
  const rows = orders.data ? [...orders.data].reverse() : null;
  const openOrders = orders.data?.filter((o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED').length ?? 0;
  const value = orders.data?.filter((o) => o.status !== 'CANCELLED').reduce((s, o) => s + o.total, 0) ?? 0;

  return (
    <>
      <PageHeader title="Orders" />

      <CommandBar>
        <Button icon="refresh" onClick={() => { orders.reload(); customers.reload(); }} busy={orders.loading}>
          Refresh
        </Button>
      </CommandBar>

      {error && <MessageBar tone="bad">{error}</MessageBar>}

      <div className="tiles">
        <Tile label="Orders" value={count(orders.data?.length)} hint="All statuses" />
        <Tile label="In flight" value={count(openOrders)} hint="Not yet delivered or cancelled" tone={openOrders > 0 ? 'warn' : 'ok'} />
        <Tile label="Booked value" value={decimal(value)} hint="Cancelled orders excluded" />
      </div>

      {/* The Class-A request class, issued exactly as a benchmark issues it. */}
      <Card title="Place an order" subtitle="POST /api/orders">
        {placed && <MessageBar tone={placed.tone}>{placed.text}</MessageBar>}

        <div className="formrow">
          <Field label="Customer" hint="Must be ACTIVE with credit to spare">
            {customers.data ? (
              <Select value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
                {customers.data.map((c) => (
                  <option key={c.id} value={c.id} disabled={c.status !== 'ACTIVE'}>
                    #{c.id} — {c.name} · {c.tier} · {decimal(c.availableCredit)} available
                    {c.status === 'ACTIVE' ? '' : ' · SUSPENDED'}
                  </option>
                ))}
              </Select>
            ) : (
              <TextInput
                type="number" min="1" step="1"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                aria-label="Customer id"
              />
            )}
          </Field>
        </div>

        <div className="lines">
          {lines.map((line, i) => (
            <div className="lines__row" key={i}>
              <Field label={i === 0 ? 'SKU' : ''}>
                <TextInput
                  value={line.sku}
                  onChange={(e) => setLine(i, { sku: e.target.value })}
                  list="order-skus"
                  placeholder="SKU-100"
                  aria-label={`Line ${i + 1} SKU`}
                />
              </Field>
              <Field label={i === 0 ? 'Quantity' : ''}>
                <TextInput
                  type="number" min="1" step="1"
                  value={line.quantity}
                  onChange={(e) => setLine(i, { quantity: e.target.value })}
                  aria-label={`Line ${i + 1} quantity`}
                />
              </Field>
              <Button
                variant="subtle"
                size="sm"
                disabled={lines.length === 1}
                title={lines.length === 1 ? 'An order needs at least one line' : 'Remove this line'}
                onClick={() => setLines((current) => current.filter((_, index) => index !== i))}
              >
                Remove
              </Button>
            </div>
          ))}
        </div>

        <datalist id="order-skus">
          {(products.data ?? []).filter((p) => p.active).map((p) => (
            <option key={p.sku} value={p.sku}>{p.name ?? ''}</option>
          ))}
        </datalist>

        <div className="commandbar" role="toolbar">
          <Button icon="plus" size="sm" onClick={() => setLines((current) => [...current, { sku: '', quantity: '1' }])}>
            Add line
          </Button>
          <div className="commandbar__spacer" />
          <Button
            variant="primary"
            onClick={place}
            busy={placing}
            disabled={!customerId || lines.some((l) => !l.sku.trim() || !(Number(l.quantity) > 0))}
          >
            Place order
          </Button>
        </div>
      </Card>

      <Card title="Order register" subtitle={`${count(orders.data?.length ?? 0)} orders`} flush>
        <DataGrid
          columns={columns}
          rows={rows}
          loading={orders.loading}
          error={orders.error}
          getKey={(o) => String(o.id)}
          empty="No orders"
          detail={{
            isOpen: (o) => open === o.id,
            render: (o) => (
              <div className="detail">
                <Facts
                  items={[
                    { label: 'Subtotal', value: decimal(o.subtotal) },
                    { label: 'Tier discount', value: <span className={o.discount ? undefined : 'muted'}>−{decimal(o.discount)}</span> },
                    { label: 'Tax', value: decimal(o.tax) },
                    { label: 'Shipping', value: decimal(o.shipping) },
                    { label: 'Total', value: <strong>{decimal(o.total)}</strong> },
                  ]}
                />
                <table className="grid grid--inset">
                  <thead>
                    <tr>
                      <th scope="col">SKU</th>
                      <th scope="col" className="num">Qty</th>
                      <th scope="col" className="num">Unit price</th>
                      <th scope="col" className="num">Volume discount</th>
                      <th scope="col" className="num">Line subtotal</th>
                      <th scope="col">Reservation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(o.lines ?? []).map((l, i) => (
                      <tr key={`${l.sku}/${i}`}>
                        <td className="key">{l.sku}</td>
                        <td className="num">{count(l.quantity)}</td>
                        <td className="num">{decimal(l.unitPrice)}</td>
                        <td className="num">{l.discountRate > 0 ? percent(l.discountRate) : <span className="muted">—</span>}</td>
                        <td className="num">{decimal(l.lineSubtotal)}</td>
                        {/* The hold this line owns. Absent means it was never taken or has
                            already been released — which is what compensation looks like. */}
                        <td className="mono muted">{l.reservationId ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ),
          }}
        />
      </Card>
    </>
  );
}
