package com.alexbank.aml.monitoring.infrastructure.messaging;

import com.alexbank.aml.monitoring.application.ObligationLedgerService;
import com.alexbank.aml.monitoring.domain.model.AlertId;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import java.time.Clock;
import java.time.Instant;
import java.util.Map;

/**
 * Discharges a regulatory obligation on learning that a Case was opened.
 *
 * This closes the loop that makes deadline misses observable: Transaction
 * Monitoring opens an obligation when it raises an alert, and only learns the
 * obligation was met when this event arrives. Silence is the signal — an
 * obligation nobody discharges is exactly the state the sweeper counts.
 *
 * Failure policy differs deliberately from Case Management's AlertRaisedListener.
 * There, a failure to process means a Case is never created, so exceptions
 * propagate and the message is retried then DLQ'd. Here, a failure to process
 * means an obligation looks undischarged when it was in fact met — a FALSE
 * BREACH. That is a measurement error, not a compliance failure, and it must
 * not be silently swallowed either: we let it propagate so the message is
 * retried, and we count parse failures separately so a systematic schema drift
 * shows up as its own metric rather than as a spurious spike in deadline misses.
 */
@Component
public class CaseOpenedListener {

    private static final Logger log = LoggerFactory.getLogger(CaseOpenedListener.class);

    private final ObligationLedgerService ledger;
    private final Clock clock;
    private final Counter caseEventsReceived;
    private final Counter unparseableEvents;

    CaseOpenedListener(ObligationLedgerService ledger,
                       Clock clock,
                       MeterRegistry meterRegistry) {
        this.ledger = ledger;
        this.clock = clock;
        this.caseEventsReceived = Counter.builder("aml.case_events.received")
                .description("Case events consumed from Case Management")
                .register(meterRegistry);
        this.unparseableEvents = Counter.builder("aml.case_events.unparseable")
                .description("Case events that could not be read — schema drift, "
                        + "distinct from a genuine deadline miss")
                .register(meterRegistry);
    }

    @KafkaListener(
            topics = "${aml.kafka.topic.case-events:aml.cases.events}",
            groupId = "transaction-monitoring-obligations",
            containerFactory = "caseEventListenerContainerFactory"
    )
    public void onCaseEvent(Map<String, Object> envelope) {
        caseEventsReceived.increment();

        // The topic carries every Case lifecycle event (opened, assigned,
        // escalated, closed). Only `case.opened` discharges an obligation.
        // Filter on the payload rather than subscribing to a narrower topic:
        // the producer's outbox routes all case events to one topic, and we do
        // not get to change that from here.
        Object alertIdRaw = envelope.get("alertId");
        if (alertIdRaw == null) {
            // Not a case-opened event (assigned/escalated/closed carry no
            // alertId), so nothing to discharge. Not an error.
            return;
        }

        AlertId alertId;
        try {
            alertId = AlertId.of(extractId(alertIdRaw));
        } catch (RuntimeException ex) {
            unparseableEvents.increment();
            log.error("Unreadable alertId on case event: {} — obligations for this "
                    + "alert will appear breached. This is a MEASUREMENT fault, "
                    + "not a compliance one.", alertIdRaw, ex);
            return;
        }

        Instant caseOpenedAt = parseOccurredAt(envelope.get("occurredAt"));
        ledger.discharge(alertId, caseOpenedAt);
    }

    /**
     * Prefer the event's own timestamp over arrival time. Using arrival time
     * would fold consumer lag into the discharge latency and, worse, would
     * make a replayed backlog look instantaneous.
     */
    private Instant parseOccurredAt(Object raw) {
        if (raw instanceof String s) {
            try {
                return Instant.parse(s);
            } catch (RuntimeException ignored) {
                // fall through
            }
        }
        if (raw instanceof Number n) {
            return Instant.ofEpochMilli(n.longValue());
        }
        log.warn("Case event has no usable occurredAt ({}); falling back to now(). "
                + "Discharge latency for this obligation includes consumer lag.", raw);
        return clock.instant();
    }

    /** The producer may serialise ids flat or wrapped as {"value": "..."}. */
    @SuppressWarnings("unchecked")
    private static String extractId(Object idField) {
        if (idField instanceof String s) {
            return s;
        }
        if (idField instanceof Map<?, ?> m) {
            Object v = ((Map<String, Object>) m).get("value");
            if (v != null) {
                return v.toString();
            }
        }
        return String.valueOf(idField);
    }
}
