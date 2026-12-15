import { useState } from 'react';
import { api, errorText } from '@/api/client';
import type { LineQuote, Product } from '@/api/types';
import { useResource } from '@/hooks/useResource';
import {
  Badge, Button, Card, CommandBar, Field, MessageBar, PageHeader, Select, TextInput, Tile,
} from '@/components/ui';
import { Column, DataGrid } from '@/components/DataGrid';
import { count, decimal, percent } from '@/lib/format';

/**
 * The volume ladder is a policy in product-service, not a number the console owns —
 * it is reproduced here only as a hint, and the quote below is what actually decides.
 * If the two ever disagree, the quote is right.
 */
const VOLUME_LADDER = '5 % from 10 units, 10 % from 50';

const COLUMNS: Column<Product>[] = [
  { key: 'sku', header: 'SKU', emphasis: true, render: (p) => p.sku },
  { key: 'name', header: 'Name', render: (p) => p.name ?? <span className="muted">—</span> },
  {
    key: 'category',
    header: 'Category',
    render: (p) => (p.category ? <Badge tone="neutral" dot={false}>{p.category}</Badge> : <span className="muted">—</span>),
  },
  { key: 'price', header: 'Unit price', align: 'right', render: (p) => decimal(p.price) },
  { key: 'tax', header: 'Tax', align: 'right', render: (p) => <span className="muted">{percent(p.taxRate)}</span> },
  {
    key: 'active',
    header: 'Status',
    render: (p) => (p.active ? <Badge tone="ok">Active</Badge> : <Badge tone="bad">Inactive</Badge>),
  },
];

export function Products() {
  const [category, setCategory] = useState('');
  const products = useResource<Product[]>(
    () => api(category ? `/products?category=${encodeURIComponent(category)}` : '/products'),
    [category],
  );

  const [sku, setSku] = useState('');
  const [name, setName] = useState('');
  const [priceInput, setPriceInput] = useState('19.99');
  const [taxInput, setTaxInput] = useState('0.08');
  const [categoryInput, setCategoryInput] = useState('general');
  const [active, setActive] = useState('true');
  const [saving, setSaving] = useState(false);
  const [saveResult, setSaveResult] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);

  const [quoteSku, setQuoteSku] = useState('');
  const [quoteQty, setQuoteQty] = useState('1');
  const [quoting, setQuoting] = useState(false);
  const [quote, setQuote] = useState<LineQuote | null>(null);
  const [quoteError, setQuoteError] = useState<string | null>(null);

  /** Upsert, not create: the same call edits an existing SKU, which is why a row's
   *  Edit action fills this form rather than opening a different one. */
  async function save() {
    setSaving(true);
    setSaveResult(null);
    try {
      const saved = await api<Product>('/products', {
        method: 'POST',
        body: {
          sku: sku.trim(),
          name: name.trim() || null,
          category: categoryInput.trim() || null,
          price: Number(priceInput),
          taxRate: Number(taxInput),
          active: active === 'true',
        },
      });
      setSaveResult({ tone: 'ok', text: `Saved ${saved.sku} at ${decimal(saved.price)} (${percent(saved.taxRate)} tax).` });
      products.reload();
    } catch (ex) {
      setSaveResult({ tone: 'bad', text: errorText(ex) });
    } finally {
      setSaving(false);
    }
  }

  async function runQuote() {
    setQuoting(true);
    setQuote(null);
    setQuoteError(null);
    try {
      setQuote(await api<LineQuote>(`/products/${encodeURIComponent(quoteSku)}/quote`, {
        method: 'POST',
        body: { quantity: Number(quoteQty) },
      }));
    } catch (ex) {
      // An inactive product is refused by the catalog, and that refusal is the same one
      // the order saga would hit — so it is reported, not swallowed.
      setQuoteError(errorText(ex));
    } finally {
      setQuoting(false);
    }
  }

  function edit(p: Product) {
    setSku(p.sku);
    setName(p.name ?? '');
    setCategoryInput(p.category ?? '');
    setPriceInput(String(p.price));
    setTaxInput(String(p.taxRate));
    setActive(String(p.active));
    setSaveResult(null);
  }

  const columns: Column<Product>[] = [
    ...COLUMNS,
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (p) => (
        <div className="grid__actions">
          <Button size="sm" onClick={() => edit(p)}>Edit</Button>
          <Button size="sm" onClick={() => { setQuoteSku(p.sku); setQuote(null); setQuoteError(null); }}>Quote</Button>
        </div>
      ),
    },
  ];

  const rows = products.data;
  const inactive = rows?.filter((p) => !p.active).length ?? 0;
  const categories = [...new Set((rows ?? []).map((p) => p.category).filter((c): c is string => !!c))].sort();

  return (
    <>
      <PageHeader title="Products" />

      <CommandBar>
        <Button icon="refresh" onClick={products.reload} busy={products.loading}>Refresh</Button>
        <div className="commandbar__spacer" />
        <Field label="">
          <Select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category filter">
            <option value="">All categories</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            {category && !categories.includes(category) && <option value={category}>{category}</option>}
          </Select>
        </Field>
      </CommandBar>

      <div className="tiles">
        <Tile label="Catalog" value={count(rows?.length)} hint={category ? `Category ${category}` : 'All categories'} />
        <Tile
          label="Inactive"
          value={count(inactive)}
          hint="Rejected at pricing, before stock is touched"
          tone={inactive > 0 ? 'warn' : 'ok'}
        />
        <Tile label="Volume discount" value="10 / 50" hint={VOLUME_LADDER} />
      </div>

      <div className="grid-2">
        {/* Upsert by SKU — the same call creates and edits, which is why a row's Edit
            action fills this form rather than opening a different one. */}
        <Card title="Add or edit a product" subtitle="POST /api/products">
          {saveResult && <MessageBar tone={saveResult.tone}>{saveResult.text}</MessageBar>}
          <div className="formrow">
            <Field label="SKU">
              <TextInput value={sku} onChange={(e) => setSku(e.target.value)} placeholder="SKU-400" />
            </Field>
            <Field label="Name">
              <TextInput value={name} onChange={(e) => setName(e.target.value)} placeholder="Product name" />
            </Field>
            <Field label="Category">
              <TextInput value={categoryInput} onChange={(e) => setCategoryInput(e.target.value)} placeholder="general" />
            </Field>
            <Field label="Unit price">
              <TextInput type="number" min="0" step="0.01" value={priceInput} onChange={(e) => setPriceInput(e.target.value)} />
            </Field>
            <Field label="Tax rate" hint="A fraction — 0.08 is 8 %">
              <TextInput type="number" min="0" max="1" step="0.001" value={taxInput} onChange={(e) => setTaxInput(e.target.value)} />
            </Field>
            <Field label="Status">
              <Select value={active} onChange={(e) => setActive(e.target.value)}>
                <option value="true">Active</option>
                <option value="false">Inactive</option>
              </Select>
            </Field>
            <Button
              variant="primary"
              icon="plus"
              onClick={save}
              busy={saving}
              disabled={!sku.trim() || !(Number(priceInput) >= 0)}
            >
              Save product
            </Button>
          </div>
        </Card>

        <Card title="Quote a line" subtitle="POST /api/products/{sku}/quote">
          {quoteError && <MessageBar tone="bad">{quoteError}</MessageBar>}
          <div className="formrow">
            <Field label="SKU">
              <TextInput
                value={quoteSku}
                onChange={(e) => setQuoteSku(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && quoteSku.trim()) void runQuote(); }}
                placeholder="SKU-100"
                list="product-skus"
              />
            </Field>
            <Field label="Quantity">
              <TextInput type="number" min="1" step="1" value={quoteQty} onChange={(e) => setQuoteQty(e.target.value)} />
            </Field>
            <Button
              onClick={runQuote}
              busy={quoting}
              disabled={!quoteSku.trim() || !(Number(quoteQty) > 0)}
            >
              Quote
            </Button>
          </div>

          {quote && (
            <table className="grid grid--inset">
              <tbody>
                <tr><td>Unit price</td><td className="num">{decimal(quote.unitPrice)}</td></tr>
                <tr>
                  <td>Volume discount</td>
                  <td className="num">
                    {quote.discountRate > 0
                      ? percent(quote.discountRate)
                      : <span className="muted">none at {count(quote.quantity)} units</span>}
                  </td>
                </tr>
                <tr><td>Line subtotal</td><td className="num">{decimal(quote.lineSubtotal)}</td></tr>
                <tr><td>Tax at {percent(quote.taxRate)}</td><td className="num">{decimal(quote.taxAmount)}</td></tr>
                <tr><td className="key">Line total</td><td className="num key">{decimal(quote.lineTotal)}</td></tr>
              </tbody>
            </table>
          )}
        </Card>
      </div>

      {/* Feeds the SKU inputs on this pane and keeps the operator from guessing. */}
      <datalist id="product-skus">
        {(rows ?? []).map((p) => <option key={p.sku} value={p.sku}>{p.name ?? ''}</option>)}
      </datalist>

      <Card title="Catalog" subtitle={`${count(rows?.length ?? 0)} products`} flush>
        <DataGrid
          columns={columns}
          rows={rows}
          loading={products.loading}
          error={products.error}
          getKey={(p) => p.sku}
          empty={category ? `No products in ${category}` : 'No products. Run make seed, or add one above.'}
        />
      </Card>
    </>
  );
}
