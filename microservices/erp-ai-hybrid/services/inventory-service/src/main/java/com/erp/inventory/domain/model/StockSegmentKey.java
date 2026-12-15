package com.erp.inventory.domain.model;

import java.util.Optional;

/**
 * The identity of one stock segment: what, where, from which batch, in what
 * condition. Stock quantities are only ever held against a full key — splitting
 * by stock type and batch is what makes "12 units on the shelf, 3 of them
 * blocked after a cold-chain excursion" representable at all.
 *
 * <p>Batch is absent for materials that are not batch-managed; every other
 * coordinate is required.
 */
public record StockSegmentKey(Sku sku, StorageBin bin, Optional<BatchNumber> batch, StockType stockType) {

    public StockSegmentKey {
        if (sku == null) throw new IllegalArgumentException("sku required");
        if (bin == null) throw new IllegalArgumentException("storage bin required");
        if (batch == null) throw new IllegalArgumentException("batch must be present or empty, not null");
        if (stockType == null) throw new IllegalArgumentException("stock type required");
    }

    public static StockSegmentKey of(Sku sku, StorageBin bin, StockType stockType) {
        return new StockSegmentKey(sku, bin, Optional.empty(), stockType);
    }

    public static StockSegmentKey of(Sku sku, StorageBin bin, BatchNumber batch, StockType stockType) {
        return new StockSegmentKey(sku, bin, Optional.of(batch), stockType);
    }

    /** The same physical stock, viewed in another condition — the target of a stock-type transfer. */
    public StockSegmentKey withStockType(StockType target) {
        return new StockSegmentKey(sku, bin, batch, target);
    }

    public Plant plant() { return bin.plant(); }

    public StorageLocation location() { return bin.location(); }

    @Override public String toString() {
        return sku + "@" + bin.path() + batch.map(b -> "/" + b).orElse("") + "[" + stockType + "]";
    }
}
