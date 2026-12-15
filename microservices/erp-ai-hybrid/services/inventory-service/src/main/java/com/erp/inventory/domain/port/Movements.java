package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.model.StockMovement;

import java.util.List;

/** Outbound port for the append-only movement ledger. */
public interface Movements {
    StockMovement append(StockMovement movement);
    List<StockMovement> findBySkuNewestFirst(Sku sku);
}
