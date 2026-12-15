package com.alexbank.aml.monitoring.application;

import com.alexbank.aml.monitoring.application.port.AlertObligationRepository;
import com.alexbank.aml.monitoring.domain.model.Alert;
import com.alexbank.aml.monitoring.domain.model.AlertId;
import com.alexbank.aml.monitoring.domain.model.AlertObligation;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicLong;

/**
 * The regulatory obligation ledger, and the metrics that make it observable.
 *
 * METRICS EMITTED (Prometheus names after Micrometer's naming convention)
 * ----------------------------------------------------------------------
 *   aml.obligations.opened            -> aml_obligations_opened_total
 *   aml.obligations.discharged        -> aml_obligations_discharged_total
 *   aml.obligations.discharged_late   -> aml_obligations_discharged_late_total
 *   aml.obligations.deadline_missed   -> aml_obligations_deadline_missed_total
 *   aml.obligations.outstanding       -> aml_obligations_outstanding   (gauge)
 *   aml.obligations.overdue           -> aml_obligations_overdue       (gauge)
 *   aml.obligation.discharge          -> aml_obligation_discharge_seconds{quantile=...}
 *
 * These are the SLIs `deadline-miss-rate`, `pipeline-completeness` and
 * `end-to-end-obligation-latency` in the KairosBench `regulatory` profile.
 *
 * WHY A SWEEPER AND NOT A REQUEST-PATH METRIC
 * -------------------------------------------
 * The failure this is built to catch is "the work never happens". Nothing on
 * the request path can observe that, because the request path is never entered
 * again. Detection therefore has to be a scheduled scan over outstanding
 * obligations. Any design that instruments only request handlers is
 * structurally incapable of seeing it — which is exactly the claim RQ2 tests.
 *
 * CARDINALITY
 * -----------
 * Deliberately untagged. Tagging by customerId or alertId would be unbounded
 * and would take Prometheus down long before it produced a result. Per-alert
 * detail belongs in the trace, not the metric.
 */
@Service
public class ObligationLedgerService {

    private static final Logger log = LoggerFactory.getLogger(ObligationLedgerService.class);

    private final AlertObligationRepository obligations;
    private final Clock clock;
    private final Duration window;
    private final int sweepBatchSize;

    private final Counter openedCounter;
    private final Counter dischargedCounter;
    private final Counter dischargedLateCounter;
    private final Counter deadlineMissedCounter;
    private final Timer dischargeTimer;

    /**
     * Gauges read from these holders rather than hitting the database on every
     * scrape. Prometheus scrapes far more often than the sweeper runs, and a
     * COUNT(*) per scrape would put avoidable load on the same database the
     * experiment is measuring.
     *
     * Consequence: gauge freshness is bounded by the sweep interval, so keep
     * the sweep interval well below the scrape interval you report on, and
     * state both in the paper's methodology.
     */
    private final AtomicLong outstandingGauge = new AtomicLong(0);
    private final AtomicLong overdueGauge = new AtomicLong(0);

    public ObligationLedgerService(
            AlertObligationRepository obligations,
            MeterRegistry meterRegistry,
            Clock clock,
            @Value("${aml.obligation.window-seconds:300}") long windowSeconds,
            @Value("${aml.obligation.sweep-batch-size:500}") int sweepBatchSize) {

        this.obligations = obligations;
        this.clock = clock;
        this.window = Duration.ofSeconds(windowSeconds);
        this.sweepBatchSize = sweepBatchSize;

        this.openedCounter = Counter.builder("aml.obligations.opened")
                .description("Regulatory obligations incurred (one per alert raised)")
                .register(meterRegistry);

        this.dischargedCounter = Counter.builder("aml.obligations.discharged")
                .description("Obligations discharged by a Case being opened")
                .register(meterRegistry);

        this.dischargedLateCounter = Counter.builder("aml.obligations.discharged_late")
                .description("Obligations discharged only after their deadline had passed")
                .register(meterRegistry);

        this.deadlineMissedCounter = Counter.builder("aml.obligations.deadline_missed")
                .description("Obligations that passed their regulatory deadline undischarged")
                .register(meterRegistry);

        this.dischargeTimer = Timer.builder("aml.obligation.discharge")
                .description("Alert raised -> Case opened, across the Kafka boundary")
                .publishPercentiles(0.5, 0.95, 0.99)
                .publishPercentileHistogram()
                .register(meterRegistry);

        Gauge.builder("aml.obligations.outstanding", outstandingGauge, AtomicLong::get)
                .description("Obligations open and still within their deadline")
                .register(meterRegistry);

        Gauge.builder("aml.obligations.overdue", overdueGauge, AtomicLong::get)
                .description("Obligations open and past their deadline — rises under fault "
                        + "while latency SLIs stay flat")
                .register(meterRegistry);
    }

    /**
     * Open an obligation for a freshly raised alert.
     *
     * MUST be called inside the same transaction that saves the Alert and
     * writes the outbox row. If the obligation were written in a separate
     * transaction, a crash between the two would leave an alert with no
     * obligation — an undetectable breach, which is worse than no ledger at
     * all. The caller ({@link EvaluateTransactionUseCase}) is already
     * {@code @Transactional}; this method joins that transaction.
     */
    public void openFor(Alert alert) {
        obligations.save(AlertObligation.open(
                alert.id(),
                alert.transactionId(),
                alert.customerId(),
                alert.raisedAt(),
                window));
        openedCounter.increment();
    }

    /**
     * Discharge the obligation for an alert, on learning a Case was opened.
     *
     * Idempotent at both levels: the domain object keeps the first discharge
     * timestamp, and the counters only move on a genuine state change. Kafka
     * is at-least-once, so a redelivered CaseOpened lands here routinely and
     * must not inflate either the count or the measured latency.
     */
    @Transactional
    public void discharge(AlertId alertId, Instant caseOpenedAt) {
        Optional<AlertObligation> found = obligations.findByAlertId(alertId);
        if (found.isEmpty()) {
            // A Case exists for an alert this service has no obligation for.
            // Not merely odd — it means the ledger is incomplete, so the
            // deadline-miss metric is understating. Loud on purpose.
            log.warn("CaseOpened for unknown obligation: alertId={}. "
                    + "Obligation ledger may be incomplete.", alertId.asString());
            return;
        }

        AlertObligation obligation = found.get();
        if (obligation.isDischarged()) {
            log.debug("Duplicate discharge ignored: alertId={}", alertId.asString());
            return;
        }

        obligation.discharge(caseOpenedAt);
        obligations.save(obligation);

        dischargedCounter.increment();
        obligation.timeToDischarge().ifPresent(dischargeTimer::record);

        if (obligation.wasDischargedLate()) {
            // Completed, but past the deadline. A completeness ratio would call
            // this healthy; the regulator would not.
            dischargedLateCounter.increment();
            log.info("Obligation discharged LATE: alertId={}, deadline={}, dischargedAt={}",
                    alertId.asString(), obligation.deadline(), obligation.dischargedAt());
        }
    }

    /**
     * Scan for obligations whose deadline has passed while still undischarged,
     * count each exactly once, and refresh the gauges.
     *
     * Triggered by {@code ObligationSweepScheduler} in the infrastructure
     * layer — the schedule is a deployment concern, the logic is not.
     *
     * @return number of newly counted breaches in this pass
     */
    @Transactional
    public int sweep() {
        Instant now = clock.instant();

        List<AlertObligation> breaches =
                obligations.findUncountedBreaches(now, sweepBatchSize);

        for (AlertObligation obligation : breaches) {
            obligation.recordBreach(now);
            obligations.save(obligation);
            deadlineMissedCounter.increment();
            log.warn("DEADLINE MISSED: alertId={}, customer={}, raisedAt={}, "
                            + "deadline={}, overdueBy={}s",
                    obligation.alertId().asString(),
                    obligation.customerId(),
                    obligation.raisedAt(),
                    obligation.deadline(),
                    obligation.overdueBy(now).toSeconds());
        }

        outstandingGauge.set(obligations.countOutstanding(now));
        overdueGauge.set(obligations.countOverdue(now));

        if (!breaches.isEmpty()) {
            log.warn("Obligation sweep counted {} new deadline misses "
                            + "({} outstanding, {} overdue)",
                    breaches.size(), outstandingGauge.get(), overdueGauge.get());
        }
        return breaches.size();
    }
}
