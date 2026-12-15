package com.erp.iot.domain.port;

import com.erp.iot.domain.model.DeviceId;

/**
 * Outbound port for at-least-once delivery bookkeeping. The edge dedupes too; this is
 * the core-side backstop for envelopes that reach iot-ingest by another route.
 */
public interface TelemetryLog {

    /** Record {@code seq} for the device; false iff it was already seen (a duplicate). */
    boolean recordIfNew(DeviceId deviceId, long seq);

    /** Sequence numbers skipped and never seen — the loss metric, never assumed zero. */
    long missingCount();
}
