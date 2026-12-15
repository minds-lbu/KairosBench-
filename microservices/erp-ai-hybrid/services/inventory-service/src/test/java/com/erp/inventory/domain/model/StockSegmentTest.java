package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static org.assertj.core.api.Assertions.*;

/**
 * The stock projection. A segment holds no business decisions of its own — it is
 * what posted documents add up to — but it does enforce the one physical truth
 * the ledger cannot: on-hand never goes negative.
 */
class StockSegmentTest {

    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final StorageBin BIN =
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "A-01");

    private static StockSegmentKey key(StockType type) {
        return StockSegmentKey.of(new Sku("SKU-900"), BIN, type);
    }

    private static StockSegment unrestricted() {
        return StockSegment.empty(key(StockType.UNRESTRICTED), EA);
    }

    private static SegmentDelta delta(StockSegmentKey k, String amount) {
        return new SegmentDelta(k, new BigDecimal(amount), EA);
    }

    @Test
    void aNewSegmentIsEmptyInItsUnit() {
        StockSegment s = unrestricted();
        assertThat(s.onHand()).isEqualTo(Quantity.zero(EA));
        assertThat(s.isEmpty()).isTrue();
        assertThat(s.uom()).isEqualTo(EA);
    }

    @Test
    void anIncreaseAddsToOnHand() {
        StockSegment s = unrestricted();
        s.apply(delta(key(StockType.UNRESTRICTED), "12"));
        assertThat(s.onHand()).isEqualTo(Quantity.of("12", EA));
    }

    @Test
    void aDecreaseRemovesFromOnHand() {
        StockSegment s = unrestricted();
        s.apply(delta(key(StockType.UNRESTRICTED), "12"));
        s.apply(delta(key(StockType.UNRESTRICTED), "-5"));
        assertThat(s.onHand()).isEqualTo(Quantity.of("7", EA));
    }

    @Test
    void aDecreaseBeyondOnHandIsRejected() {
        StockSegment s = unrestricted();
        s.apply(delta(key(StockType.UNRESTRICTED), "3"));
        assertThatThrownBy(() -> s.apply(delta(key(StockType.UNRESTRICTED), "-4")))
                .isInstanceOf(InsufficientStock.class);
        assertThat(s.onHand()).isEqualTo(Quantity.of("3", EA));   // unchanged on failure
    }

    @Test
    void theApplicabilityCheckDoesNotMutate() {
        StockSegment s = unrestricted();
        s.apply(delta(key(StockType.UNRESTRICTED), "3"));
        s.checkCanApply(delta(key(StockType.UNRESTRICTED), "-3"));
        assertThat(s.onHand()).isEqualTo(Quantity.of("3", EA));
    }

    @Test
    void aDeltaInAnotherUnitIsRejected() {
        StockSegment s = unrestricted();
        assertThatThrownBy(() -> s.apply(
                new SegmentDelta(key(StockType.UNRESTRICTED), new BigDecimal("1"), new UnitOfMeasure("BOX"))))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void aDeltaForAnotherSegmentIsRejected() {
        StockSegment s = unrestricted();
        assertThatThrownBy(() -> s.apply(delta(key(StockType.BLOCKED), "1")))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void onlyUnrestrictedStockCountsTowardsAvailability() {
        StockSegment blocked = StockSegment.empty(key(StockType.BLOCKED), EA);
        blocked.apply(delta(key(StockType.BLOCKED), "6"));
        assertThat(blocked.onHand()).isEqualTo(Quantity.of("6", EA));
        assertThat(blocked.countsTowardsAvailability()).isFalse();
        assertThat(unrestricted().countsTowardsAvailability()).isTrue();
    }

    // ---- available-to-promise -------------------------------------------

    private StockSegment stocked(String units) {
        StockSegment s = unrestricted();
        s.apply(delta(key(StockType.UNRESTRICTED), units));
        return s;
    }

    @Test
    void availableIsOnHandLessReserved() {
        StockSegment s = stocked("10");
        s.hold(Quantity.of("3", EA));
        assertThat(s.onHand()).isEqualTo(Quantity.of("10", EA));
        assertThat(s.reserved()).isEqualTo(Quantity.of("3", EA));
        assertThat(s.available()).isEqualTo(Quantity.of("7", EA));
    }

    @Test
    void aHoldBeyondAvailableIsRejected() {
        StockSegment s = stocked("10");
        s.hold(Quantity.of("8", EA));
        assertThatThrownBy(() -> s.hold(Quantity.of("3", EA))).isInstanceOf(InsufficientStock.class);
        assertThat(s.reserved()).isEqualTo(Quantity.of("8", EA));      // unchanged on failure
    }

    @Test
    void releasingAHoldReturnsUnitsToAvailable() {
        StockSegment s = stocked("10");
        s.hold(Quantity.of("4", EA));
        s.releaseHold(Quantity.of("4", EA));
        assertThat(s.reserved()).isEqualTo(Quantity.zero(EA));
        assertThat(s.available()).isEqualTo(Quantity.of("10", EA));
    }

    /**
     * Committing only clears the hold. The on-hand reduction is a posted goods issue —
     * keeping the two apart is what stops a shipment being counted twice.
     */
    @Test
    void committingAHoldClearsTheReservationButNotOnHand() {
        StockSegment s = stocked("10");
        s.hold(Quantity.of("4", EA));
        s.commitHold(Quantity.of("4", EA));
        assertThat(s.reserved()).isEqualTo(Quantity.zero(EA));
        assertThat(s.onHand()).isEqualTo(Quantity.of("10", EA));
    }

    @Test
    void stockThatIsNotAvailableForUseHasNoAvailability() {
        StockSegment blocked = StockSegment.empty(key(StockType.BLOCKED), EA);
        blocked.apply(delta(key(StockType.BLOCKED), "6"));
        assertThat(blocked.onHand()).isEqualTo(Quantity.of("6", EA));
        assertThat(blocked.available()).isEqualTo(Quantity.zero(EA));
        assertThatThrownBy(() -> blocked.hold(Quantity.of("1", EA))).isInstanceOf(InsufficientStock.class);
    }

    /** A goods issue consumes units that were held for it, so it checks on-hand, not available. */
    @Test
    void aPostedIssueMayDrawOnReservedUnits() {
        StockSegment s = stocked("10");
        s.hold(Quantity.of("10", EA));
        s.apply(delta(key(StockType.UNRESTRICTED), "-10"));
        assertThat(s.onHand()).isEqualTo(Quantity.zero(EA));
    }
}
