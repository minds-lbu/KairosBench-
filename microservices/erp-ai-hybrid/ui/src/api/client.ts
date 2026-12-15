/**
 * Transport. Everything the console does goes through /api, which nginx proxies to
 * api-gateway, so the console is subject to exactly the same JWT gate as any other
 * client — if a call works here it works for anyone.
 */

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, detail?: string) {
    super(detail || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
  }
}

let token = '';
let onUnauthorized: () => void = () => {};

export function setToken(next: string): void {
  token = next;
}

/** Registered by the auth provider. Keeps the transport from importing React state. */
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
}

/** Bodies the proxy produces rather than the API. */
const PROXY_PHRASE: Record<number, string> = {
  502: 'Gateway unreachable',
  503: 'Service unavailable',
  504: 'Gateway timed out',
};

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, signal } = options;

  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });

  // The gateway is the JWT boundary. A 401 means the session is over, not that the
  // request was malformed — drop straight back to the gate rather than rendering half
  // a console full of empty tables.
  if (res.status === 401) {
    onUnauthorized();
    throw new ApiError(401, 'Session expired');
  }

  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }

  if (!res.ok) {
    // Only a JSON body is something the API actually said. A string body here is the
    // proxy talking — nginx's 502 page rendered verbatim once, markup and all, across
    // the sign-in gate. Anything that did not parse gets a phrase, not an echo.
    const fromApi =
      data && typeof data === 'object'
        ? ((data as Record<string, unknown>).detail as string) ??
          ((data as Record<string, unknown>).message as string)
        : '';
    throw new ApiError(res.status, fromApi || PROXY_PHRASE[res.status] || `Request failed (${res.status})`);
  }

  return data as T;
}

export const isApiError = (e: unknown): e is ApiError => e instanceof ApiError;

export const errorText = (e: unknown): string =>
  isApiError(e) ? e.message : e instanceof Error ? e.message : 'Unexpected error';
