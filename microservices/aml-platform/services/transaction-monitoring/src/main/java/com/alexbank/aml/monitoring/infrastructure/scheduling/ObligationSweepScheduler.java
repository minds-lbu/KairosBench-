package com.alexbank.aml.monitoring.infrastructure.scheduling;

import com.alexbank.aml.monitoring.application.ObligationLedgerService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Drives the obligation deadline sweep.
 *
 * The schedule is a deployment concern and lives here; the logic is a use case
 * and lives in {@link ObligationLedgerService}. Keeping them apart means the
 * sweep can be unit-tested against a fixed clock without Spring's scheduler.
 *
 * CHOOSING THE INTERVAL (this affects reported results — set it deliberately)
 * --------------------------------------------------------------------------
 * The sweep interval bounds detection latency: a breach is counted somewhere
 * between 0 and one interval after it occurs. It also bounds gauge freshness,
 * since the gauges are refreshed here rather than on scrape.
 *
 * Constraint: sweep interval < Prometheus scrape interval, or scrapes will
 * repeatedly read the same stale gauge value and the overdue curve will look
 * like a staircase that is an artefact of this setting rather than of system
 * behaviour.
 *
 * Report both the sweep interval and the scrape interval in the methodology.
 * A reviewer who cannot tell whether a 15-second detection delay came from the
 * system or from this constant will assume the latter.
 */
@Component
@EnableScheduling
public class ObligationSweepScheduler {

    private static final Logger log = LoggerFactory.getLogger(ObligationSweepScheduler.class);

    private final ObligationLedgerService ledger;

    ObligationSweepScheduler(ObligationLedgerService ledger) {
        this.ledger = ledger;
    }

    @Scheduled(
            fixedDelayString = "${aml.obligation.sweep-interval-ms:10000}",
            initialDelayString = "${aml.obligation.sweep-initial-delay-ms:15000}"
    )
    public void sweep() {
        try {
            ledger.sweep();
        } catch (RuntimeException ex) {
            // Never let a sweep failure kill the scheduler thread. If this
            // throws out, Spring stops rescheduling and deadline misses stop
            // being counted entirely — the metric would silently flatline and
            // read as "no breaches", which is the most dangerous possible
            // failure for this particular signal.
            log.error("Obligation sweep failed; will retry on next interval", ex);
        }
    }
}
