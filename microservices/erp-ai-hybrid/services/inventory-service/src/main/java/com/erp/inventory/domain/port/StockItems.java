package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.model.StockItem;

import java.util.List;
import java.util.Optional;

/**
 * Outbound port for {@link StockItem} persistence. {@link #findForUpdate} must
 * take a pessimistic row lock so concurrent reservations on the same sku cannot
 * oversell — the no-oversell invariant depends on it.
 */
public interface StockItems {
    Optional<StockItem> findBySku(Sku sku);
    Optional<StockItem> findForUpdate(Sku sku);
    StockItem save(StockItem item);
    List<StockItem> findAll();
}
