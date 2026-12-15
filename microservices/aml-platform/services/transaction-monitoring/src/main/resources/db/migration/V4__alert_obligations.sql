-- V4: Regulatory obligation ledger.
--
-- WHY: Raising an alert starts a compliance duty, it does not end one. The
-- alert must produce an open Case within a regulatory window. If it does not,
-- the obligation is breached — and that breach is invisible to every
-- latency- and error-based signal the platform emits, because the symptom is
-- that work stops happening rather than that work becomes slow.
--
-- Concretely: if the outbox dispatcher stalls, or Kafka drops the partition,
-- or Case Management commits its offset then crashes, then
-- /transactions/evaluate keeps answering 200 in single-digit milliseconds,
-- p99 stays flat, the error rate stays zero, and no Case is ever opened.
-- This table is what makes that state observable.
--
-- HOW: One row per raised alert, written in the SAME transaction as the alert
-- and its outbox row. Discharged when Case Management's CaseOpened event
-- comes back. A scheduled sweep counts obligations whose deadline passed
-- while still undischarged.
--
-- Failure modes and what this table shows:
--   - outbox dispatcher stalls     -> discharged_at stays NULL -> breach
--   - Kafka loses the message      -> discharged_at stays NULL -> breach
--   - consumer crashes post-commit -> discharged_at stays NULL -> breach
--   - consumer merely slow         -> discharged_at set late   -> discharged late
--   - this service crashes         -> no obligation row, and no alert either
--                                     (same transaction — consistent, not silent)

CREATE TABLE IF NOT EXISTS alert_obligations (
    alert_id            UUID         PRIMARY KEY,
    transaction_id      UUID         NOT NULL,
    customer_id         VARCHAR(64)  NOT NULL,
    raised_at           TIMESTAMPTZ  NOT NULL,
    deadline            TIMESTAMPTZ  NOT NULL,
    discharged_at       TIMESTAMPTZ,
    -- Set when the sweeper counts the breach, so a breach is counted exactly
    -- once regardless of how many sweeps observe it. Without this the metric
    -- would measure the sweep interval rather than the system.
    breach_recorded_at  TIMESTAMPTZ,

    CONSTRAINT chk_deadline_after_raised CHECK (deadline > raised_at)
);

-- The sweeper's query: past deadline, undischarged, breach not yet counted.
-- Partial index — the rows it matches are a small minority in a healthy
-- system, and exactly the rows that matter in an unhealthy one.
CREATE INDEX IF NOT EXISTS idx_obligations_uncounted_breach
    ON alert_obligations (deadline)
    WHERE discharged_at IS NULL AND breach_recorded_at IS NULL;

-- Gauge queries: outstanding (within deadline) and overdue (past it).
CREATE INDEX IF NOT EXISTS idx_obligations_open
    ON alert_obligations (deadline)
    WHERE discharged_at IS NULL;

-- Analysis: discharge-latency distribution over a run window.
CREATE INDEX IF NOT EXISTS idx_obligations_raised_at
    ON alert_obligations (raised_at DESC);
