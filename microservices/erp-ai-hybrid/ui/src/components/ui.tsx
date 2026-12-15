import { forwardRef } from 'react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react';

/* ---- icons ----------------------------------------------------------------
   Drawn inline rather than pulled from an icon font. Fluent's icon set is not
   redistributable, and a webfont would be one more external asset in an image that
   is meant to build offline. These are 16px stroke glyphs, sized by the text. */

export type IconName =
  | 'overview' | 'stock' | 'orders' | 'ledger' | 'coldchain' | 'assist'
  | 'customers' | 'products' | 'count'
  | 'refresh' | 'signout' | 'menu' | 'send' | 'search' | 'plus' | 'undo' | 'chevron'
  | 'info' | 'warning' | 'error' | 'success';

const PATHS: Record<IconName, ReactNode> = {
  overview: (<><rect x="2" y="2" width="5" height="5" rx="1" /><rect x="9" y="2" width="5" height="5" rx="1" /><rect x="2" y="9" width="5" height="5" rx="1" /><rect x="9" y="9" width="5" height="5" rx="1" /></>),
  stock: (<><path d="M2 5l6-3 6 3v6l-6 3-6-3z" /><path d="M2 5l6 3 6-3" /><path d="M8 8v6" /></>),
  orders: (<><path d="M3 3h10v11l-2-1-2 1-2-1-2 1z" /><path d="M6 6h4" /><path d="M6 9h4" /></>),
  ledger: (<><path d="M4 2h5l3 3v9H4z" /><path d="M9 2v3h3" /><path d="M6 9h4" /><path d="M6 11.5h4" /></>),
  coldchain: (<><path d="M8 2v12" /><path d="M3 5l10 6" /><path d="M13 5L3 11" /></>),
  assist: (<><path d="M2 3.5h12v8H6l-3 3v-3H2z" /><path d="M5.5 7.5h5" /></>),
  customers: (<><circle cx="6" cy="5.5" r="2.5" /><path d="M1.5 13.5c0-2.5 2-4 4.5-4s4.5 1.5 4.5 4" /><path d="M11 3.4a2.5 2.5 0 0 1 0 4.2" /><path d="M12 10c1.6.5 2.5 1.7 2.5 3.5" /></>),
  products: (<><path d="M2.5 4.5h11v9h-11z" /><path d="M2.5 4.5L4 2h8l1.5 2.5" /><path d="M6.5 7.5h3" /></>),
  count: (<><path d="M4 2h8v12H4z" /><path d="M6.5 5.5h3" /><path d="M6.5 8.5h3" /><path d="M6.5 11.5h1.5" /></>),
  refresh: (<><path d="M13.5 8a5.5 5.5 0 1 1-1.7-3.9" /><path d="M13.5 2v3.2h-3.2" /></>),
  signout: (<><path d="M6.5 14H3V2h3.5" /><path d="M10 11l3-3-3-3" /><path d="M13 8H6" /></>),
  menu: (<><path d="M2.5 4h11" /><path d="M2.5 8h11" /><path d="M2.5 12h11" /></>),
  send: (<><path d="M2 8l12-5.5-4 13-2.5-5z" /><path d="M7.5 10.5L14 2.5" /></>),
  search: (<><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5L14 14" /></>),
  plus: (<><path d="M8 3v10" /><path d="M3 8h10" /></>),
  undo: (<><path d="M2.5 8a5.5 5.5 0 1 0 1.7-3.9" /><path d="M2.5 2v3.2h3.2" /></>),
  chevron: (<><path d="M6 4l4 4-4 4" /></>),
  info: (<><circle cx="8" cy="8" r="6" /><path d="M8 7.5v4" /><path d="M8 5.2v.6" /></>),
  warning: (<><path d="M8 2l6 11H2z" /><path d="M8 6.5v3.2" /><path d="M8 11.2v.6" /></>),
  error: (<><circle cx="8" cy="8" r="6" /><path d="M6 6l4 4" /><path d="M10 6l-4 4" /></>),
  success: (<><circle cx="8" cy="8" r="6" /><path d="M5.2 8.2l2 2 3.6-4" /></>),
};

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" focusable="false"
      fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"
    >
      {PATHS[name]}
    </svg>
  );
}

/* ---- button --------------------------------------------------------------- */

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'default' | 'primary' | 'subtle' | 'danger';
  size?: 'md' | 'sm';
  icon?: IconName;
  busy?: boolean;
};

export function Button({ variant = 'default', size = 'md', icon, busy, children, className, disabled, ...rest }: ButtonProps) {
  const classes = ['btn'];
  if (variant !== 'default') classes.push(`btn--${variant}`);
  if (size === 'sm') classes.push('btn--sm');
  if (className) classes.push(className);
  return (
    <button className={classes.join(' ')} disabled={disabled || busy} {...rest}>
      {busy ? <span className="spinner" /> : icon ? <Icon name={icon} /> : null}
      {children}
    </button>
  );
}

/* ---- badge ---------------------------------------------------------------- */

export type Tone = 'neutral' | 'ok' | 'warn' | 'bad' | 'info';

export function Badge({ tone = 'neutral', dot = true, children }: { tone?: Tone; dot?: boolean; children: ReactNode }) {
  const cls = ['badge'];
  if (tone !== 'neutral') cls.push(`badge--${tone}`);
  if (!dot) cls.push('badge--plain');
  return <span className={cls.join(' ')}>{children}</span>;
}

/* ---- card ----------------------------------------------------------------- */

export function Card({ title, subtitle, actions, flush, children }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; flush?: boolean; children: ReactNode;
}) {
  return (
    <section className="card">
      {(title || actions) && (
        <header className="card__head">
          <div>
            {title && <h2 className="card__title">{title}</h2>}
            {subtitle && <div className="card__sub">{subtitle}</div>}
          </div>
          <div className="card__spacer" />
          {actions}
        </header>
      )}
      <div className={flush ? 'card__body card__body--flush' : 'card__body'}>{children}</div>
    </section>
  );
}

/* ---- page scaffolding ----------------------------------------------------- */

export function PageHeader({ title }: { title: string }) {
  return (
    <div className="page__head">
      <h1 className="page__title">{title}</h1>
    </div>
  );
}

export function CommandBar({ children }: { children: ReactNode }) {
  return <div className="commandbar" role="toolbar">{children}</div>;
}

/* ---- fields --------------------------------------------------------------- */

type FieldProps = { label: string; hint?: ReactNode; children: ReactNode };

export function Field({ label, hint, children }: FieldProps) {
  return (
    <label className="field">
      <span className="field__label">{label}</span>
      {children}
      {hint && <span className="field__hint">{hint}</span>}
    </label>
  );
}

/** forwardRef so a pane can focus the field after a request settles. */
export const TextInput = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  (props, ref) => <input ref={ref} className="input" {...props} />,
);
TextInput.displayName = 'TextInput';

export const Select = (props: SelectHTMLAttributes<HTMLSelectElement>) => (
  <select className="select" {...props} />
);

/* ---- message bar ---------------------------------------------------------- */

const MSG_ICON: Record<Exclude<Tone, 'neutral'>, IconName> = {
  ok: 'success', warn: 'warning', bad: 'error', info: 'info',
};

export function MessageBar({ tone = 'info', children }: { tone?: Exclude<Tone, 'neutral'>; children: ReactNode }) {
  return (
    <div className={tone === 'info' ? 'msgbar' : `msgbar msgbar--${tone}`} role={tone === 'bad' ? 'alert' : 'status'}>
      <span className="msgbar__icon"><Icon name={MSG_ICON[tone]} /></span>
      <span className="msgbar__text">{children}</span>
    </div>
  );
}

/* ---- metric tile ---------------------------------------------------------- */

export function Tile({ label, value, hint, tone = 'info' }: {
  label: string; value: ReactNode; hint?: ReactNode; tone?: Exclude<Tone, 'neutral'>;
}) {
  const cls = ['tile'];
  if (tone === 'ok') cls.push('tile--ok');
  if (tone === 'warn') cls.push('tile--warn');
  if (tone === 'bad') cls.push('tile--bad');
  return (
    <div className={cls.join(' ')}>
      <div className="tile__label">{label}</div>
      <div className="tile__value">{value}</div>
      {hint && <div className="tile__hint">{hint}</div>}
    </div>
  );
}

/* ---- meter ---------------------------------------------------------------- */

/**
 * A proportion against a ceiling — how much of a credit line is drawn, how much of a
 * cold-chain budget is spent. The bar is not decoration: two customers can both be
 * "approved" and be in visibly different positions, and a column of numbers hides that.
 * An unset or zero ceiling renders as absent rather than as a full bar.
 */
export function Meter({ value, max, label }: { value: number; max: number; label: string }) {
  if (!(max > 0)) return <span className="muted">—</span>;
  const ratio = Math.min(Math.max(value / max, 0), 1);
  const tone = ratio >= 1 ? 'bad' : ratio >= 0.9 ? 'warn' : 'ok';
  return (
    <span
      className={`meter meter--${tone}`}
      role="meter"
      aria-label={label}
      aria-valuenow={Math.round(ratio * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <span className="meter__fill" style={{ width: `${ratio * 100}%` }} />
    </span>
  );
}

/* ---- facts ---------------------------------------------------------------- */

/** Label/value pairs for a detail view. A description list rather than a table:
 *  these are properties of one record, not rows of comparable things. */
export function Facts({ items }: { items: Array<{ label: string; value: ReactNode }> }) {
  return (
    <dl className="facts">
      {items.map((f) => (
        <div className="facts__item" key={f.label}>
          <dt className="facts__label">{f.label}</dt>
          <dd className="facts__value">{f.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/* ---- segmented control ---------------------------------------------------- */

/**
 * A small set of mutually exclusive choices, rendered as one control rather than as
 * loose buttons, so the alternatives read as alternatives. Options may be individually
 * disabled — Architecture B does not exist for every request class, and a control that
 * offers it anyway would be lying about the system.
 */
export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T;
  options: Array<{ value: T; label: string; title?: string; disabled?: boolean }>;
  onChange: (next: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          disabled={o.disabled}
          title={o.title}
          className={value === o.value ? 'segmented__opt segmented__opt--on' : 'segmented__opt'}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
