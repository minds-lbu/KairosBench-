const DASH = '—';

/**
 * Fixed-decimal quantity, thousands grouped. Ledger figures carry three decimals and
 * warehouse quantities run to seven digits — `1000000.000` is a number nobody reads
 * correctly at a glance, `1,000,000.000` is.
 */
export function decimal(v: number | null | undefined, places = 2): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return DASH;
  return Number(v).toLocaleString(undefined, {
    minimumFractionDigits: places,
    maximumFractionDigits: places,
  });
}

/** Grouped integer, for counts that a human reads rather than reconciles. */
export function count(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return DASH;
  return Number(v).toLocaleString();
}

/**
 * A rate that arrives as a fraction, shown as a percentage. The services send `0.05`
 * for a five percent tier discount; rendering that verbatim next to a currency column
 * reads as five units of money. Trailing zeros are dropped — `5%`, not `5.0%` — but a
 * rate finer than a whole point keeps its decimal.
 */
export function percent(v: number | null | undefined, places = 1): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return DASH;
  return `${Number((Number(v) * 100).toFixed(places))}%`;
}

/** ISO instant to `YYYY-MM-DD HH:MM:SS`, without pretending to know the viewer's zone. */
export function timestamp(iso: string | null | undefined): string {
  if (!iso) return DASH;
  return String(iso).slice(0, 19).replace('T', ' ');
}

export function initials(name: string): string {
  const parts = name.split(/[-_.\s]+/).filter(Boolean);
  const first = parts[0]?.[0] ?? '?';
  const second = parts.length > 1 ? parts[parts.length - 1]?.[0] ?? '' : '';
  return (first + second).toUpperCase();
}
