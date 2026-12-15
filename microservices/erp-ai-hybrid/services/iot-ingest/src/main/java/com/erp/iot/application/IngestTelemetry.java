package com.erp.iot.application;

import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.domain.port.TelemetryLog;
import com.erp.iot.domain.port.TelemetryPublisher;

/**
 * Stage 1 — accept an envelope from the edge and put it on telemetry.raw.
 *
 * Deliberately does nothing else. Keeping ingest free of business logic is what lets
 * the ambient-load experiments (B8) drive this path at 10k msg/s without dragging the
 * detection and decision stages along for the ride.
 */
public class IngestTelemetry {

    private final TelemetryLog log;
    private final TelemetryPublisher publisher;

    public IngestTelemetry(TelemetryLog log, TelemetryPublisher publisher) {
        this.log = log;
        this.publisher = publisher;
    }

    /** True iff the envelope was accepted and published; false if unsupported or a duplicate. */
    public boolean accept(TelemetryEnvelope envelope) {
        if (!envelope.isSupported()) {
            return false;  // unknown schema version — dropped, never guessed at
        }
        if (!log.recordIfNew(envelope.deviceId(), envelope.seq())) {
            return false;  // at-least-once delivery: duplicates are normal, not errors
        }
        publisher.publishRaw(envelope);
        return true;
    }
}
