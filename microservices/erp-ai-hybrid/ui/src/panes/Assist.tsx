import { useEffect, useRef, useState } from 'react';
import { api, errorText, isApiError } from '@/api/client';
import type { AssistPoll, AssistResponse, AssistSubmission, NlLookupResponse } from '@/api/types';
import { Button, Card, PageHeader, Segmented, TextInput } from '@/components/ui';
import { decimal } from '@/lib/format';

type Mode = 'B' | 'A-prime';
type Architecture = 'sync' | 'async';

const MODES: Record<Mode, { label: string; path: string; placeholder: string; hint: string }> = {
  B: {
    label: 'Class B',
    path: 'POST /api/v1/assist',
    placeholder: 'What is the return policy for opened electronics?',
    hint: 'Knowledge question answering',
  },
  'A-prime': {
    label: 'Class A′',
    path: 'POST /api/orders/nl-lookup',
    placeholder: 'What is the status of order 1?',
    hint: 'Order lookup through the AI path',
  },
};

/** How long the console will wait for an async result, and how often it asks. Polling is
 *  the client's problem, not the architecture's: the queue residence that Benchmark 6
 *  reports comes from the trace, not from this loop. */
const POLL_INTERVAL_MS = 400;
const POLL_TIMEOUT_MS = 60_000;

interface Entry {
  id: number;
  who: string;
  text: string;
  tone?: 'error' | 'dim';
}

let sequence = 0;

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export function Assist() {
  const [mode, setMode] = useState<Mode>('B');
  const [architecture, setArchitecture] = useState<Architecture>('sync');
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [entries, setEntries] = useState<Entry[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  // A poll loop outlives the click that started it. Left unguarded it would keep asking
  // after the operator has navigated away from the pane.
  //
  // The flag is cleared on mount, not just set on unmount, and that is not belt-and-braces:
  // StrictMode mounts, unmounts and remounts every component in development. A guard that
  // is only ever set latches on that throwaway unmount and never clears, so the very first
  // async request answers "Polling abandoned" before the worker has had a chance to reply.
  const abandoned = useRef(false);
  useEffect(() => {
    abandoned.current = false;
    return () => { abandoned.current = true; };
  }, []);

  const append = (who: string, text: string, tone?: Entry['tone']) =>
    setEntries((list) => [...list, { id: ++sequence, who, text, tone }]);

  /**
   * Switching to A′ drops the architecture back to sync rather than remembering an async
   * choice that class cannot honour. Without this the control reads Sync — because A′
   * forces it — while the state underneath still says async, and switching back to B
   * silently re-arms a path the operator only chose once.
   */
  function selectMode(next: Mode) {
    setMode(next);
    if (next !== 'B') setArchitecture('sync');
  }

  /** Architecture B: submit, then ask until the worker has published a result. The 202
   *  the gateway answers while pending is a success, so it arrives as data — `status`
   *  is what separates "not yet" from "here it is". */
  async function awaitAsyncResult(requestId: string): Promise<AssistPoll> {
    const deadline = Date.now() + POLL_TIMEOUT_MS;
    for (;;) {
      const result = await api<AssistPoll>(`/v1/assist/async/${encodeURIComponent(requestId)}`);
      if (result.status !== 'PENDING') return result;
      if (abandoned.current) throw new Error('Polling abandoned');
      if (Date.now() > deadline) {
        throw new Error(`No result after ${POLL_TIMEOUT_MS / 1000} s. The request is still queued — rag-worker may be down or lagging.`);
      }
      await sleep(POLL_INTERVAL_MS);
    }
  }

  function report(label: string, result: AssistResponse, elapsedMs: number) {
    // A degraded answer is a legitimate outcome under fail_open, not a failure — but
    // it must be shown as degraded rather than passed off as a normal answer.
    if (result.degraded) {
      append(label, `Degraded — ${result.reason ?? 'the AI layer is unavailable'}`, 'error');
      return;
    }
    append(label, result.answer || '(empty answer)');
    if (result.sources?.length) {
      const titles = result.sources
        .map((s) => (typeof s === 'string' ? s : s.title ?? s.id ?? ''))
        .filter(Boolean);
      if (titles.length) append('Sources', titles.join(' · '), 'dim');
    }
    append('Elapsed', `${Math.round(elapsedMs)} ms, browser wall clock`, 'dim');
  }

  async function send() {
    const q = question.trim();
    if (!q || busy) return;
    append('Operator', q);
    setQuestion('');
    setBusy(true);
    const startedAt = performance.now();

    try {
      if (mode === 'A-prime') {
        const r = await api<NlLookupResponse>('/orders/nl-lookup', { method: 'POST', body: { query: q } });
        if (r.degraded) {
          append('Class A′', `Degraded — ${r.hint ?? 'extraction unavailable'}`, 'error');
        } else {
          append('Class A′', (r.answer ?? '').trim() || '(no answer text)');
          if (r.order?.id !== undefined) {
            append('Resolved', `Order #${r.order.id} · ${r.order.status} · total ${decimal(r.order.total)}`, 'dim');
          }
          append('Elapsed', `${Math.round(performance.now() - startedAt)} ms, browser wall clock`, 'dim');
        }
      } else if (architecture === 'sync') {
        const r = await api<AssistResponse>('/v1/assist', { method: 'POST', body: { query: q } });
        report('Class B · sync', r, performance.now() - startedAt);
      } else {
        const submission = await api<AssistSubmission>('/v1/assist/async', { method: 'POST', body: { query: q } });
        append('Submitted', `${submission.requestId} — accepted onto assist.requests, ${Math.round(performance.now() - startedAt)} ms to acknowledge`, 'dim');
        const r = await awaitAsyncResult(submission.requestId);
        report('Class B · async', r, performance.now() - startedAt);
      }
    } catch (ex) {
      // 503 is fail_closed refusing to answer rather than guessing — a designed outcome.
      const closed = isApiError(ex) && ex.status === 503;
      append('Error', closed ? 'The AI layer is unavailable and the gateway is configured fail_closed, so no answer was invented.' : errorText(ex), 'error');
    } finally {
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  const active = MODES[mode];
  // Class A′ has no queue. Offering an async toggle for it would invent a path the
  // system does not have.
  const asyncAvailable = mode === 'B';
  const effective: Architecture = asyncAvailable ? architecture : 'sync';
  const path = mode === 'A-prime'
    ? active.path
    : effective === 'sync' ? 'POST /api/v1/assist' : 'POST /api/v1/assist/async → GET /api/v1/assist/async/{id}';

  return (
    <>
      <PageHeader title="Assist" />

      <Card
        title="Conversation"
        subtitle={<code>{path}</code>}
        actions={
          <div className="toggles">
            <Segmented
              label="Request class"
              value={mode}
              onChange={selectMode}
              options={[
                { value: 'B', label: 'Class B', title: MODES.B.hint },
                { value: 'A-prime', label: 'Class A′', title: MODES['A-prime'].hint },
              ]}
            />
            <Segmented
              label="Architecture"
              value={effective}
              onChange={(next) => setArchitecture(next)}
              options={[
                { value: 'sync', label: 'Sync', title: 'Architecture A — request/response through llm-gateway' },
                {
                  value: 'async',
                  label: 'Async',
                  disabled: !asyncAvailable,
                  title: asyncAvailable
                    ? 'Architecture B — Kafka submit and poll, via rag-worker'
                    : 'Class A′ has no queued path',
                },
              ]}
            />
          </div>
        }
        flush
      >
        <div className="log log--scroll">
          {entries.length === 0
            ? <div className="log__empty">Ask something to start. Answers are returned through the gateway, never from the console.</div>
            : entries.map((e) => (
              <div className="log__row" key={e.id}>
                <div className="log__who">{e.who}</div>
                <div className={e.tone === 'error' ? 'log__text log__text--err' : e.tone === 'dim' ? 'log__text log__text--dim' : 'log__text'}>
                  {e.text}
                </div>
              </div>
            ))}
          {busy && (
            <div className="log__row">
              <div className="log__who">{active.label}</div>
              <div className="log__text muted">
                <span className="spinner" />{' '}
                {effective === 'async' && mode === 'B'
                  ? 'Queued — polling for a result…'
                  : 'Waiting for the AI layer…'}
              </div>
            </div>
          )}
        </div>

        <div className="composer">
          <TextInput
            ref={inputRef}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void send(); }}
            placeholder={active.placeholder}
            aria-label="Question"
            disabled={busy}
          />
          {/* Disabled while empty: the previous console accepted the click and did
              nothing, which read as the AI layer being down. */}
          <Button variant="primary" icon="send" onClick={send} busy={busy} disabled={!question.trim()}>
            Send
          </Button>
        </div>
      </Card>
    </>
  );
}
