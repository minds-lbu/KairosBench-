import { api, isApiError } from '@/api/client';
import type { Customer, Order, Product, StockLine } from '@/api/types';
import { useResource, type Resource } from '@/hooks/useResource';
import { Badge, Button, CommandBar, Card, PageHeader, Tile } from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal } from '@/lib/format';

interface RequestClass {
  id: string;
  definition: string;
  path: string;
  driver: 'Console' | 'Machine';
  ai: boolean;
}

/** The methodology spine. These five rows are what every measurement is grouped by. */
const CLASSES: RequestClass[] = [
  { id: 'A', definition: 'Baseline ERP flow, no AI involvement', path: 'POST /api/orders', driver: 'Console', ai: false },
  { id: 'A′', definition: 'Same goal as an order read, reached through the AI path', path: 'POST /api/orders/nl-lookup', driver: 'Console', ai: true },
  { id: 'B', definition: 'Net-new capability, no non-AI equivalent', path: 'POST /api/v1/assist', driver: 'Console', ai: true },
  { id: 'C0', definition: 'Telemetry divergence resolved by a deterministic rule', path: 'iot-ingest → ERP write', driver: 'Machine', ai: false },
  { id: 'C1', definition: 'The same divergence, resolved by a RAG decision', path: 'iot-ingest → llm-gateway', driver: 'Machine', ai: true },
];

const CLASS_COLUMNS: Column<RequestClass>[] = [
  { key: 'id', header: 'Class', emphasis: true, render: (r) => <Badge tone={r.ai ? 'info' : 'neutral'} dot={false}>{r.id}</Badge> },
  { key: 'definition', header: 'Definition', render: (r) => r.definition },
  { key: 'path', header: 'Entry point', render: (r) => <samp>{r.path}</samp> },
  { key: 'driver', header: 'Driven by', render: (r) => <span className="muted">{r.driver}</span> },
];

interface Probe {
  service: string;
  path: string;
  resource: Resource<unknown[]>;
}

const PROBE_COLUMNS: Column<Probe>[] = [
  { key: 'service', header: 'Service', emphasis: true, render: (p) => p.service },
  { key: 'path', header: 'Read', render: (p) => <samp>{p.path}</samp> },
  {
    key: 'state',
    header: 'State',
    render: ({ resource }) => {
      if (resource.loading && !resource.data) return <Badge tone="neutral">Checking…</Badge>;
      if (!resource.error) return <Badge tone="ok">Reachable</Badge>;
      // A 502 is the proxy failing to reach the gateway; anything else came back
      // through the gateway and is therefore the service's own answer.
      const status = isApiError(resource.error) ? resource.error.status : 0;
      return <Badge tone="bad">{status === 502 ? 'Gateway unreachable' : `Failed (${status || 'network'})`}</Badge>;
    },
  },
  { key: 'records', header: 'Records', align: 'right', render: (p) => count(p.resource.data?.length) },
];

export function Overview() {
  const stock = useResource<StockLine[]>(() => api('/stock'));
  const orders = useResource<Order[]>(() => api('/orders'));
  const customers = useResource<Customer[]>(() => api('/customers'));
  const products = useResource<Product[]>(() => api('/products'));

  const reloadAll = () => { stock.reload(); orders.reload(); customers.reload(); products.reload(); };
  const busy = stock.loading || orders.loading || customers.loading || products.loading;

  const low = stock.data?.filter((s) => s.lowStock).length ?? 0;
  const inFlight = orders.data?.filter((o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED').length ?? 0;
  const suspended = customers.data?.filter((c) => c.status !== 'ACTIVE').length ?? 0;
  const booked = orders.data?.filter((o) => o.status !== 'CANCELLED').reduce((sum, o) => sum + o.total, 0) ?? 0;

  const probes: Probe[] = [
    { service: 'customer-service', path: 'GET /api/customers', resource: customers as Resource<unknown[]> },
    { service: 'product-service', path: 'GET /api/products', resource: products as Resource<unknown[]> },
    { service: 'inventory-service', path: 'GET /api/stock', resource: stock as Resource<unknown[]> },
    { service: 'order-service', path: 'GET /api/orders', resource: orders as Resource<unknown[]> },
  ];
  const reachable = probes.filter((p) => !p.resource.error).length;

  return (
    <>
      <PageHeader title="Overview" />

      <CommandBar>
        <Button icon="refresh" onClick={reloadAll} busy={busy}>Refresh</Button>
      </CommandBar>

      <div className="tiles">
        <Tile
          label="ERP core"
          value={`${reachable} / ${probes.length}`}
          hint="Services answering through the gateway"
          tone={reachable === probes.length ? 'ok' : reachable === 0 ? 'bad' : 'warn'}
        />
        <Tile
          label="Customers"
          value={count(customers.data?.length)}
          hint={suspended > 0 ? `${count(suspended)} suspended` : 'All active'}
          tone={suspended > 0 ? 'warn' : 'ok'}
        />
        <Tile label="Products" value={count(products.data?.length)} hint="Catalog entries" />
        {/* Low stock rides on the SKU count rather than taking a tile of its own: it is a
            property of these lines, not a sixth independent figure, and six tiles wrap to
            five and an orphan on a wide screen. */}
        <Tile
          label="Stock lines"
          value={count(stock.data?.length)}
          hint={low > 0 ? `${count(low)} at or below reorder point` : 'None at or below reorder point'}
          tone={low > 0 ? 'warn' : 'ok'}
        />
        <Tile
          label="Orders"
          value={count(orders.data?.length)}
          hint={`${count(inFlight)} in flight · ${decimal(booked)} booked`}
        />
      </div>

      {/* The AI layer is deliberately absent from these probes: every call to it is a
          request of a measured class, so a background health check would put console
          traffic in the traces the study reads. */}
      <Card title="Reachability" flush>
        <DataGrid columns={PROBE_COLUMNS} rows={probes} getKey={(p) => p.service} />
      </Card>

      <Card title="Request classes" flush>
        <DataGrid columns={CLASS_COLUMNS} rows={CLASSES} getKey={(r) => r.id} />
      </Card>
    </>
  );
}
