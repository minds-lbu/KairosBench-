package com.alexbank.aml.monitoring.domain.model;

import java.time.Duration;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;

/**
 * A regulatory obligation incurred when an Alert is raised.
 *
 * WHY THIS EXISTS
 * ---------------
 * Raising an alert is not the end of the compliance duty — it is the start of
 * one. The alert must result in an open Case within a regulatory window. If it
 * does not, the obligation is breached, irrespective of how fast any individual
 * HTTP request was served.
 *
 * That distinction is the whole point. Consider what happens when the outbox
 * dispatcher stalls, or Kafka drops the partition, or Case Management crashes
 * after committing its offset:
 *
 *   - /transactions/evaluate keeps returning 200 in single-digit milliseconds
 *   - p99 latency is flat
 *   - the error rate is zero
 *   - and no Case is ever opened
 *
 * Every latency- and error-based SLI reads green through that. The obligation
 * ledger is what makes it visible: an obligation opened and never discharged
 * within its window is a breach, and breaches are counted by a scheduled sweep
 * rather than by anything on the request path.
 *
 * A deadline miss CANNOT be detected in the request path, because the defining
 * symptom is that the request path is never entered again. This is why the
 * sweeper exists and why it is not an implementation detail.
 *
 * Pure domain: no Spring, no JPA, no Micrometer (enforced by
 * HexagonalArchitectureTest).
 */
public final class AlertObligation {

    private final AlertId alertId;
    private final TransactionId transactionId;
    private final String customerId;
    private final Instant raisedAt;
    private final Instant deadline;

    /** When a Case was confirmed open for this alert. Null while outstanding. */
    private Instant dischargedAt;

    /**
     * When the sweeper first recorded this obligation as breached. Null until
     * then. Exists so a breach is counted exactly once no matter how many
     * times the sweeper runs — without it, every sweep would re-count every
     * outstanding breach and the metric would be a function of sweep interval
     * rather than of system behaviour.
     */
    private Instant breachRecordedAt;

    public AlertObligation(AlertId alertId,
                           TransactionId transactionId,
                           String customerId,
                           Instant raisedAt,
                           Instant deadline,
                           Instant dischargedAt,
                           Instant breachRecordedAt) {
        this.alertId = Objects.requireNonNull(alertId, "alertId");
        this.transactionId = Objects.requireNonNull(transactionId, "transactionId");
        this.customerId = Objects.requireNonNull(customerId, "customerId");
        this.raisedAt = Objects.requireNonNull(raisedAt, "raisedAt");
        this.deadline = Objects.requireNonNull(deadline, "deadline");
        this.dischargedAt = dischargedAt;
        this.breachRecordedAt = breachRecordedAt;
    }

    /** Open a new obligation with a window measured from the moment of raising. */
    public static AlertObligation open(AlertId alertId,
                                       TransactionId transactionId,
                                       String customerId,
                                       Instant raisedAt,
                                       Duration window) {
        Objects.requireNonNull(window, "window");
        if (window.isNegative() || window.isZero()) {
            throw new IllegalArgumentException("obligation window must be positive");
        }
        return new AlertObligation(alertId, transactionId, customerId,
                raisedAt, raisedAt.plus(window), null, null);
    }

    /**
     * Record that a Case was opened for this alert.
     *
     * Idempotent: a repeat discharge keeps the FIRST timestamp. At-least-once
     * Kafka delivery means the same CaseOpened can arrive twice, and the
     * second arrival must not inflate the measured discharge latency.
     */
    public void discharge(Instant at) {
        Objects.requireNonNull(at, "at");
        if (dischargedAt == null) {
            dischargedAt = at;
        }
    }

    /** Mark the breach as counted. Idempotent, for the same reason. */
    public void recordBreach(Instant at) {
        Objects.requireNonNull(at, "at");
        if (breachRecordedAt == null) {
            breachRecordedAt = at;
        }
    }

    public boolean isDischarged() {
        return dischargedAt != null;
    }

    /** Past its deadline and still not discharged, as of {@code now}. */
    public boolean isOverdue(Instant now) {
        return !isDischarged() && now.isAfter(deadline);
    }

    /**
     * Discharged, but only after the deadline had already passed.
     *
     * Distinct from {@link #isOverdue} and worth counting separately: the work
     * did eventually complete, so a completeness ratio would look healthy,
     * while the regulatory deadline was still missed. A system that is merely
     * slow and a system that is losing work produce the same completeness
     * number and different late-discharge numbers.
     */
    public boolean wasDischargedLate() {
        return isDischarged() && dischargedAt.isAfter(deadline);
    }

    public boolean isBreachRecorded() {
        return breachRecordedAt != null;
    }

    /** Time from raising to discharge. Empty while outstanding. */
    public Optional<Duration> timeToDischarge() {
        return dischargedAt == null
                ? Optional.empty()
                : Optional.of(Duration.between(raisedAt, dischargedAt));
    }

    /** How far past the deadline this obligation is, as of {@code now}. */
    public Duration overdueBy(Instant now) {
        if (isDischarged() || !now.isAfter(deadline)) {
            return Duration.ZERO;
        }
        return Duration.between(deadline, now);
    }

    public AlertId alertId()               { return alertId; }
    public TransactionId transactionId()   { return transactionId; }
    public String customerId()             { return customerId; }
    public Instant raisedAt()              { return raisedAt; }
    public Instant deadline()              { return deadline; }
    public Instant dischargedAt()          { return dischargedAt; }
    public Instant breachRecordedAt()      { return breachRecordedAt; }

    @Override
    public boolean equals(Object o) {
        if (this == o) return true;
        if (!(o instanceof AlertObligation other)) return false;
        return alertId.equals(other.alertId);
    }

    @Override
    public int hashCode() {
        return alertId.hashCode();
    }

    @Override
    public String toString() {
        return "AlertObligation[alert=%s, deadline=%s, discharged=%s]"
                .formatted(alertId.asString(), deadline, dischargedAt);
    }
}
