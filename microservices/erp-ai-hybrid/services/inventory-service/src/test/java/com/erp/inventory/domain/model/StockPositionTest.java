package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Available-to-promise across a material's segments in one plant.
 *
 * <p>The whole reason stock is split by condition: on-hand and available are different
 * numbers, and a cold-chain quarantine changes the second without touching the first.
 */
class StockPositionTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final Plant PLANT = new Plant("1000");
    private static final StorageLocation SLOC = new StorageLocation(PLANT, "0001");
    private static final StorageBin BIN_A = new StorageBin(SLOC, "A-01");
    private static final StorageBin BIN_B = new StorageBin(SLOC, "B-02");

    private static StockSegment segment(StorageBin bin, StockType type, String onHand) {
        StockSegmentKey key = StockSegmentKey.of(SKU, bin, type);
        StockSegment s = StockSegment.empty(key, EA);
        if (!new BigDecimal(onHand).equals(BigDecimal.ZERO)) {
            s.apply(new SegmentDelta(key, new BigDecimal(onHand), EA));
        }
        return s;
    }

    @Test
    void anEmptyPositionIsZeroInTheGivenUnit() {
        StockPosition p = StockPosition.of(SKU, PLANT, List.of(), EA);
        assertThat(p.onHand()).isEqualTo(Quantity.zero(EA));
        assertThat(p.available()).isEqualTo(Quantity.zero(EA));
        assertThat(p.unavailable()).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void onHandSumsEveryBinAndCondition() {
        StockPosition p = StockPosition.of(SKU, PLANT, List.of(
                segment(BIN_A, StockType.UNRESTRICTED, "10"),
                segment(BIN_B, StockType.UNRESTRICTED, "5"),
                segment(BIN_A, StockType.BLOCKED, "3")), EA);

        assertThat(p.onHand()).isEqualTo(Quantity.of("18", EA));
    }

    @Test
    void onlyUnrestrictedStockIsAvailable() {
        StockPosition p = StockPosition.of(SKU, PLANT, List.of(
                segment(BIN_A, StockType.UNRESTRICTED, "10"),
                segment(BIN_A, StockType.QUALITY_INSPECTION, "4"),
                segment(BIN_A, StockType.BLOCKED, "3")), EA);

        assertThat(p.available()).isEqualTo(Quantity.of("10", EA));
        assertThat(p.unavailable()).isEqualTo(Quantity.of("7", EA));
    }

    @Test
    void reservationsReduceAvailabilityButNotOnHand() {
        StockSegment a = segment(BIN_A, StockType.UNRESTRICTED, "10");
        a.hold(Quantity.of("4", EA));

        StockPosition p = StockPosition.of(SKU, PLANT, List.of(a), EA);

        assertThat(p.onHand()).isEqualTo(Quantity.of("10", EA));
        assertThat(p.reserved()).isEqualTo(Quantity.of("4", EA));
        assertThat(p.available()).isEqualTo(Quantity.of("6", EA));
    }

    /** A cold-chain quarantine is exactly this: on-hand unchanged, availability gone. */
    @Test
    void quarantiningStockRemovesAvailabilityWithoutLosingOnHand() {
        StockPosition before = StockPosition.of(SKU, PLANT,
                List.of(segment(BIN_A, StockType.UNRESTRICTED, "12")), EA);
        StockPosition after = StockPosition.of(SKU, PLANT,
                List.of(segment(BIN_A, StockType.QUALITY_INSPECTION, "12")), EA);

        assertThat(after.onHand()).isEqualTo(before.onHand());
        assertThat(after.available()).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void segmentsFromAnotherPlantAreRejected() {
        StockSegmentKey elsewhere = StockSegmentKey.of(SKU,
                new StorageBin(new StorageLocation(new Plant("2000"), "0001"), "A-01"),
                StockType.UNRESTRICTED);

        assertThatThrownBy(() -> StockPosition.of(SKU, PLANT,
                List.of(StockSegment.empty(elsewhere, EA)), EA))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void segmentsForAnotherMaterialAreRejected() {
        StockSegmentKey other = StockSegmentKey.of(new Sku("SKU-1"), BIN_A, StockType.UNRESTRICTED);

        assertThatThrownBy(() -> StockPosition.of(SKU, PLANT,
                List.of(StockSegment.empty(other, EA)), EA))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
