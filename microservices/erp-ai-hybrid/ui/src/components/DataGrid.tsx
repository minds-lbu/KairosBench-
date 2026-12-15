import type { ReactNode } from 'react';
import { ApiError } from '@/api/client';

export interface Column<T> {
  key: string;
  header: string;
  align?: 'left' | 'right';
  /** Renders the strongest identifier in the row (SKU, order id, batch number). */
  emphasis?: boolean;
  render: (row: T) => ReactNode;
}

interface DataGridProps<T> {
  columns: Column<T>[];
  rows: T[] | null;
  loading?: boolean;
  error?: Error | null;
  getKey: (row: T, index: number) => string;
  /** Shown when the request succeeded and returned nothing. */
  empty?: ReactNode;
  /**
   * Lets a pane translate a status into a designed outcome rather than a failure —
   * a 404 on the ledger means the deployed build predates Phase 5, not that the
   * console is broken. Returning undefined falls through to the error message.
   */
  explainError?: (error: ApiError) => ReactNode | undefined;
  /**
   * An expanded row, rendered underneath its summary rather than in a panel beside it.
   * A row's detail is *about* that row — an order's lines only mean anything next to the
   * order they belong to — and moving it elsewhere makes the reader hold the identifier
   * in their head while they look at the other thing.
   */
  detail?: {
    isOpen: (row: T) => boolean;
    render: (row: T) => ReactNode;
  };
  /**
   * Scroll the body instead of growing the page. For an unbounded log — a SKU's movement
   * history runs to hundreds of rows — an uncapped grid pushes everything after it off
   * the screen, and next to a short grid in the same row it leaves a column of nothing.
   * Capping also gives the sticky header something to stick to.
   */
  capped?: boolean;
}

export function DataGrid<T>({
  columns, rows, loading, error, getKey, empty = 'No records', explainError, detail, capped,
}: DataGridProps<T>) {
  const span = columns.length;

  const state = (content: ReactNode) => (
    <tr>
      <td colSpan={span}>
        <div className="grid__state">{content}</div>
      </td>
    </tr>
  );

  let body: ReactNode;
  if (loading && !rows) {
    body = state(<><span className="spinner" /> Loading…</>);
  } else if (error) {
    const explained = error instanceof ApiError ? explainError?.(error) : undefined;
    body = state(explained ?? error.message);
  } else if (!rows || rows.length === 0) {
    body = state(empty);
  } else {
    body = rows.flatMap((row, i) => {
      const key = getKey(row, i);
      const open = detail?.isOpen(row) ?? false;
      const summary = (
        <tr key={key} className={open ? 'grid__row--open' : undefined}>
          {columns.map((c) => (
            <td key={c.key} className={[c.align === 'right' ? 'num' : '', c.emphasis ? 'key' : ''].filter(Boolean).join(' ')}>
              {c.render(row)}
            </td>
          ))}
        </tr>
      );
      if (!open || !detail) return [summary];
      return [
        summary,
        <tr key={`${key}::detail`} className="grid__detail">
          <td colSpan={span}>{detail.render(row)}</td>
        </tr>,
      ];
    });
  }

  return (
    <div className={capped ? 'gridwrap gridwrap--capped' : 'gridwrap'}>
      <table className="grid">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.align === 'right' ? 'num' : undefined} scope="col">{c.header}</th>
            ))}
          </tr>
        </thead>
        <tbody>{body}</tbody>
      </table>
    </div>
  );
}
