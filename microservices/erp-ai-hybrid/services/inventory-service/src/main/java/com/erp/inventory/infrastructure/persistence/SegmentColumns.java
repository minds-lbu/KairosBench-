package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.*;

/**
 * Flattens a {@link StockSegmentKey} into columns and back.
 *
 * <p>An absent batch is stored as the empty string, never NULL. Postgres treats NULLs
 * as distinct in a unique index, so a nullable batch column would let two
 * "unbatched" segments for the same material and bin both insert — silently splitting
 * one stock position in two.
 */
final class SegmentColumns {

    static final String NO_BATCH = "";

    private SegmentColumns() {}

    static String batch(StockSegmentKey key) {
        return key.batch().map(BatchNumber::value).orElse(NO_BATCH);
    }

    static StockSegmentKey toKey(String sku, String plant, String storageLocation, String bin,
                                 String batch, StockType stockType) {
        StorageBin storageBin = new StorageBin(
                new StorageLocation(new Plant(plant), storageLocation), bin);
        return batch == null || batch.isBlank()
                ? StockSegmentKey.of(new Sku(sku), storageBin, stockType)
                : StockSegmentKey.of(new Sku(sku), storageBin, new BatchNumber(batch), stockType);
    }
}
