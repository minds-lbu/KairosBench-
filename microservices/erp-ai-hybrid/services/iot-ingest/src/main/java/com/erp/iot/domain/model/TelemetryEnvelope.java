package com.erp.iot.domain.model;

import java.util.List;
import java.util.Optional;

/**
 * A protocol-v1 telemetry envelope (docs/iot/device-protocol.md §1).
 *
 * {@code seq} — not {@code sentAt} — is the ordering and loss-detection key: device
 * clocks drift, so the timestamp is never used for latency arithmetic.
 */
public record TelemetryEnvelope(
        int schemaVersion,
        DeviceId deviceId,
        String fwVersion,
        Sku sku,
        long seq,
        String sentAt,
        String traceparent,
        List<Reading> readings) {

    public static final int SUPPORTED_SCHEMA = 1;

    public TelemetryEnvelope {
        if (deviceId == null) throw new IllegalArgumentException("deviceId required");
        if (seq < 0) throw new IllegalArgumentException("seq must not be negative");
        readings = readings == null ? List.of() : List.copyOf(readings);
    }

    /** Unknown schema versions are dropped rather than guessed at. */
    public boolean isSupported() { return schemaVersion == SUPPORTED_SCHEMA; }

    public Optional<Reading> reading(String stream) {
        return readings.stream().filter(r -> r.stream().equals(stream)).findFirst();
    }
}
