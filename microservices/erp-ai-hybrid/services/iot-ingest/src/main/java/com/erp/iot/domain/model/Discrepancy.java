package com.erp.iot.domain.model;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * An open divergence awaiting a decision.
 *
 * It carries two pieces of temporal context that a single reading does not have, and
 * that decide the C0-vs-C1 outcome:
 *
 *   {@code recentObservations} — the last N observed unit counts for this SKU;
 *   {@code persistedMillis}    — how long this divergence has been continuously open.
 *
 * A pick in flight is short-lived and clears itself once the gate scan lands; genuine
 * shrinkage persists. C0 cannot use either field — it sees one number by construction.
 * C1 gets both, plus the retrieved policy that says how long the scan window is.
 */
public record Discrepancy(
        String id,
        Sku sku,
        DeviceId deviceId,
        Divergence divergence,
        long seq,
        Instant detectedAt,
        List<Double> recentObservations,
        long persistedMillis) {

    public Discrepancy {
        if (sku == null || divergence == null) {
            throw new IllegalArgumentException("sku and divergence required");
        }
        recentObservations = recentObservations == null ? List.of() : List.copyOf(recentObservations);
    }

    public static Discrepancy of(Sku sku, DeviceId deviceId, Divergence divergence, long seq,
                                 Instant detectedAt, List<Double> history, long persistedMillis) {
        return new Discrepancy(UUID.randomUUID().toString(), sku, deviceId, divergence, seq,
                detectedAt, history, persistedMillis);
    }
}
