package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.util.Optional;

import static org.assertj.core.api.Assertions.*;

/**
 * The organisational structure stock is held against: plant → storage location →
 * storage bin, further split by batch and stock type. The split is the point —
 * the same physical shelf holds unrestricted and blocked stock as separate
 * segments, which is how a cold-chain excursion removes units from ATP without
 * deleting them.
 */
class StockSegmentKeyTest {

    private static final Plant PLANT = new Plant("1000");
    private static final StorageLocation SLOC = new StorageLocation(PLANT, "0001");
    private static final StorageBin BIN = new StorageBin(SLOC, "A-01");
    private static final Sku SKU = new Sku("SKU-900");

    @Test
    void organisationalUnitsComposeIntoAPath() {
        assertThat(PLANT.code()).isEqualTo("1000");
        assertThat(SLOC.path()).isEqualTo("1000/0001");
        assertThat(BIN.path()).isEqualTo("1000/0001/A-01");
    }

    @Test
    void aBinKnowsItsPlant() {
        assertThat(BIN.plant()).isEqualTo(PLANT);
    }

    @Test
    void anUnbatchedKeyHasNoBatch() {
        StockSegmentKey key = StockSegmentKey.of(SKU, BIN, StockType.UNRESTRICTED);
        assertThat(key.batch()).isEmpty();
        assertThat(key.stockType()).isEqualTo(StockType.UNRESTRICTED);
    }

    @Test
    void keysWithTheSameCoordinatesAreEqual() {
        assertThat(StockSegmentKey.of(SKU, BIN, StockType.UNRESTRICTED))
                .isEqualTo(StockSegmentKey.of(new Sku("SKU-900"),
                        new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "A-01"),
                        StockType.UNRESTRICTED));
    }

    @Test
    void stockTypeSeparatesSegmentsOnTheSameBin() {
        assertThat(StockSegmentKey.of(SKU, BIN, StockType.UNRESTRICTED))
                .isNotEqualTo(StockSegmentKey.of(SKU, BIN, StockType.BLOCKED));
    }

    @Test
    void batchSeparatesSegmentsOnTheSameBin() {
        StockSegmentKey b1 = StockSegmentKey.of(SKU, BIN, new BatchNumber("B-1"), StockType.UNRESTRICTED);
        StockSegmentKey b2 = StockSegmentKey.of(SKU, BIN, new BatchNumber("B-2"), StockType.UNRESTRICTED);
        assertThat(b1).isNotEqualTo(b2);
        assertThat(b1.batch()).isEqualTo(Optional.of(new BatchNumber("B-1")));
    }

    @Test
    void aKeyRetargetedToAnotherStockTypeKeepsEveryOtherCoordinate() {
        StockSegmentKey unrestricted = StockSegmentKey.of(SKU, BIN, new BatchNumber("B-1"), StockType.UNRESTRICTED);
        StockSegmentKey blocked = unrestricted.withStockType(StockType.BLOCKED);
        assertThat(blocked.sku()).isEqualTo(SKU);
        assertThat(blocked.bin()).isEqualTo(BIN);
        assertThat(blocked.batch()).isEqualTo(unrestricted.batch());
        assertThat(blocked.stockType()).isEqualTo(StockType.BLOCKED);
    }

    @Test
    void onlyUnrestrictedStockCountsTowardsAvailability() {
        assertThat(StockType.UNRESTRICTED.availableForUse()).isTrue();
        assertThat(StockType.QUALITY_INSPECTION.availableForUse()).isFalse();
        assertThat(StockType.BLOCKED.availableForUse()).isFalse();
    }

    @Test
    void organisationalCodesAreValidated() {
        assertThatThrownBy(() -> new Plant(" ")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new StorageLocation(PLANT, "")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new StorageBin(SLOC, null)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new StorageLocation(null, "0001")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new BatchNumber("")).isInstanceOf(IllegalArgumentException.class);
    }
}
