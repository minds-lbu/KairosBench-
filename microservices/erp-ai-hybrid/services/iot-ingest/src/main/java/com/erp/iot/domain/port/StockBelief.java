package com.erp.iot.domain.port;

import com.erp.iot.domain.model.Sku;

import java.util.Optional;

/**
 * Outbound port for what the ERP currently believes is on hand — the other half of the
 * divergence. Empty when the SKU is unknown or inventory-service is unreachable; a
 * missing belief means no discrepancy can be asserted, not that one exists.
 */
public interface StockBelief {
    Optional<Integer> onHand(Sku sku);
}
