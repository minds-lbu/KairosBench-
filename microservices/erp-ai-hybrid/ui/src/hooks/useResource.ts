import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '@/api/client';

export interface Resource<T> {
  data: T | null;
  error: ApiError | Error | null;
  loading: boolean;
  reload: () => void;
}

/**
 * Server state for one read. Deliberately hand-rolled rather than pulling in a query
 * library: this repository is a research artefact, and every dependency is one more
 * thing a reviewer has to take on trust. What it does buy is the three states every
 * pane needs — loading, error, and loaded — so no pane invents its own.
 *
 * The generation counter is what stops a slow first request from overwriting the
 * result of a faster second one.
 */
export function useResource<T>(fetcher: () => Promise<T>, deps: unknown[] = []): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);

  const generation = useRef(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  useEffect(() => {
    const mine = ++generation.current;
    setLoading(true);
    fetcherRef.current()
      .then((value) => {
        if (generation.current !== mine) return;
        setData(value);
        setError(null);
      })
      .catch((e: unknown) => {
        if (generation.current !== mine) return;
        setError(e instanceof Error ? e : new Error(String(e)));
        setData(null);
      })
      .finally(() => {
        if (generation.current === mine) setLoading(false);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, loading, reload };
}
