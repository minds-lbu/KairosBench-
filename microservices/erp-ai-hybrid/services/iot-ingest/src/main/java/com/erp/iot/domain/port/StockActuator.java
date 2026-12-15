package com.erp.iot.domain.port;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Sku;

import java.util.Optional;

/**
 * Outbound port that writes ERP state — the boundary that makes Class C an actuation
 * path rather than another read. Everything upstream of this call is observation;
 * everything downstream is a mutation the oracle can score.
 *
 * <p>Two operations, matching the two acting outcomes in {@code Action}. Both are
 * reachable by <b>C0 and C1 alike</b>: the paired comparison requires an identical
 * outcome set, so the classes may differ in <em>when</em> they choose to correct rather
 * than count, never in what they are able to do.
 *
 * <p>Each returns the resulting document reference, or empty when the write did not
 * land. A failed actuation is never silently successful — the discrepancy stays open and
 * the divergence integral keeps charging for it.
 */
public interface StockActuator {

    /** Correct the book figure to the observed count ({@code ADJUST}). */
    Optional<String> correct(Sku sku, DeviceId device, int observedUnits, String reason, String decisionId);

    /** Raise a physical recount and leave the book figure alone ({@code FLAG_FOR_COUNT}). */
    Optional<String> openCount(Sku sku, DeviceId device, int observedUnits, String reason, String decisionId);
}
