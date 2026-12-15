package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.Plant;
import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.model.StockSegment;
import com.erp.inventory.domain.model.StockSegmentKey;

import java.util.List;
import java.util.Optional;

/**
 * Outbound port for the stock projection. {@link #findForUpdate} must take a
 * pessimistic row lock, for the same reason {@code StockItems.findForUpdate}
 * does: concurrent postings against one segment must serialise or the
 * no-negative-stock invariant is only advisory.
 */
public interface StockSegments {
    Optional<StockSegment> find(StockSegmentKey key);
    Optional<StockSegment> findForUpdate(StockSegmentKey key);

    /** Every segment holding {@code batch}, in any bin and any stock type. */
    List<StockSegment> findByBatch(BatchNumber batch);

    /** Every segment for one material in one plant — the input to a stock position. */
    List<StockSegment> findBySkuAndPlant(Sku sku, Plant plant);

    StockSegment save(StockSegment segment);
}
