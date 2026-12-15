package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.LocalDate;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Segment-level allocation — what a reservation resolves to once stock has a topology.
 *
 * <p>FEFO is applied at segment granularity rather than batch granularity because one
 * batch can sit in several bins; the ordering policy ({@link Batch#BY_EXPIRY_THEN_NUMBER}
 * plus {@link Batch#isUsable}) is the same one {@code FefoAllocator} uses, so the two
 * cannot drift apart.
 */
class ReserveFromSegmentsTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final Plant PLANT = new Plant("1000");
    private static final StorageLocation SLOC = new StorageLocation(PLANT, "0001");
    private static final StorageBin BIN_A = new StorageBin(SLOC, "A-01");
    private static final StorageBin BIN_B = new StorageBin(SLOC, "B-02");
    private static final LocalDate TODAY = LocalDate.of(2026, 8, 2);
    private static final LocalDate MADE = LocalDate.of(2026, 7, 1);

    private Fakes.Segments segments;
    private Fakes.BatchStore batches;
    private ReserveFromSegments reserve;

    @BeforeEach
    void setUp() {
        segments = new Fakes.Segments();
        batches = new Fakes.BatchStore();
        reserve = new ReserveFromSegments(segments, batches);
    }

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private StockSegmentKey seed(StorageBin bin, BatchNumber batch, String onHand) {
        StockSegmentKey key = batch == null
                ? StockSegmentKey.of(SKU, bin, StockType.UNRESTRICTED)
                : StockSegmentKey.of(SKU, bin, batch, StockType.UNRESTRICTED);
        StockSegment s = StockSegment.empty(key, EA);
        s.apply(new SegmentDelta(key, qty(onHand).amount(), EA));
        segments.save(s);
        return key;
    }

    private BatchNumber batch(String number, LocalDate expiresOn) {
        BatchNumber n = new BatchNumber(number);
        batches.save(Batch.create(SKU, n, MADE, expiresOn));
        return n;
    }

    private Quantity reservedIn(StockSegmentKey key) {
        return segments.find(key).map(StockSegment::reserved).orElse(Quantity.zero(EA));
    }

    // ---- ordering -------------------------------------------------------

    @Test
    void allocatesFromTheEarliestExpiringBatchFirst() {
        StockSegmentKey late = seed(BIN_A, batch("B-LATE", TODAY.plusDays(30)), "10");
        StockSegmentKey soon = seed(BIN_B, batch("B-SOON", TODAY.plusDays(3)), "10");

        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("4"), TODAY);

        assertThat(holds).containsExactly(new SegmentHold(soon, qty("4")));
        assertThat(reservedIn(soon)).isEqualTo(qty("4"));
        assertThat(reservedIn(late)).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void spillsAcrossSegmentsWhenTheFirstIsShort() {
        StockSegmentKey late = seed(BIN_A, batch("B-LATE", TODAY.plusDays(30)), "10");
        StockSegmentKey soon = seed(BIN_B, batch("B-SOON", TODAY.plusDays(3)), "5");

        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("12"), TODAY);

        assertThat(holds).containsExactly(
                new SegmentHold(soon, qty("5")),
                new SegmentHold(late, qty("7")));
    }

    /** Perishable stock goes first; unbatched segments are the tail, in bin order. */
    @Test
    void batchedSegmentsAreDrawnBeforeUnbatchedOnes() {
        StockSegmentKey unbatched = seed(BIN_A, null, "10");
        StockSegmentKey batched = seed(BIN_B, batch("B-1", TODAY.plusDays(30)), "5");

        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("7"), TODAY);

        assertThat(holds).containsExactly(
                new SegmentHold(batched, qty("5")),
                new SegmentHold(unbatched, qty("2")));
    }

    @Test
    void unbatchedSegmentsAreDrawnInBinOrder() {
        StockSegmentKey b = seed(BIN_B, null, "10");
        StockSegmentKey a = seed(BIN_A, null, "10");

        assertThat(reserve.allocate(SKU, PLANT, qty("3"), TODAY))
                .containsExactly(new SegmentHold(a, qty("3")));
        assertThat(reservedIn(b)).isEqualTo(Quantity.zero(EA));
    }

    // ---- usability ------------------------------------------------------

    @Test
    void skipsSegmentsWhoseBatchIsNotUsable() {
        BatchNumber quarantined = batch("B-BAD", TODAY.plusDays(1));
        batches.byNumber(quarantined).orElseThrow().quarantine(new ReasonCode("EXCURSION"));
        StockSegmentKey bad = seed(BIN_A, quarantined, "10");
        StockSegmentKey good = seed(BIN_B, batch("B-GOOD", TODAY.plusDays(30)), "10");

        assertThat(reserve.allocate(SKU, PLANT, qty("4"), TODAY))
                .containsExactly(new SegmentHold(good, qty("4")));
        assertThat(reservedIn(bad)).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void skipsSegmentsWhoseBatchHasExpired() {
        StockSegmentKey expired = seed(BIN_A, batch("B-OLD", TODAY.minusDays(1)), "10");
        StockSegmentKey good = seed(BIN_B, batch("B-GOOD", TODAY.plusDays(30)), "10");

        assertThat(reserve.allocate(SKU, PLANT, qty("4"), TODAY))
                .containsExactly(new SegmentHold(good, qty("4")));
        assertThat(reservedIn(expired)).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void skipsSegmentsThatAreNotAvailableForUse() {
        StockSegmentKey blocked = StockSegmentKey.of(SKU, BIN_A, StockType.BLOCKED);
        StockSegment s = StockSegment.empty(blocked, EA);
        s.apply(new SegmentDelta(blocked, qty("10").amount(), EA));
        segments.save(s);
        StockSegmentKey good = seed(BIN_B, null, "4");

        assertThat(reserve.allocate(SKU, PLANT, qty("4"), TODAY))
                .containsExactly(new SegmentHold(good, qty("4")));
    }

    @Test
    void alreadyReservedUnitsAreNotAllocatedAgain() {
        StockSegmentKey key = seed(BIN_A, null, "10");
        reserve.allocate(SKU, PLANT, qty("6"), TODAY);

        assertThatThrownBy(() -> reserve.allocate(SKU, PLANT, qty("5"), TODAY))
                .isInstanceOf(InsufficientStock.class);
        assertThat(reservedIn(key)).isEqualTo(qty("6"));
    }

    // ---- atomicity ------------------------------------------------------

    @Test
    void aShortfallHoldsNothingAtAll() {
        StockSegmentKey a = seed(BIN_A, null, "3");
        StockSegmentKey b = seed(BIN_B, null, "4");

        assertThatThrownBy(() -> reserve.allocate(SKU, PLANT, qty("20"), TODAY))
                .isInstanceOf(InsufficientStock.class);

        assertThat(reservedIn(a)).isEqualTo(Quantity.zero(EA));
        assertThat(reservedIn(b)).isEqualTo(Quantity.zero(EA));
    }

    @Test
    void noStockAtAllIsAShortfall() {
        assertThatThrownBy(() -> reserve.allocate(SKU, PLANT, qty("1"), TODAY))
                .isInstanceOf(InsufficientStock.class);
    }

    // ---- release and commit ---------------------------------------------

    @Test
    void releasingReturnsTheHeldUnits() {
        StockSegmentKey key = seed(BIN_A, null, "10");
        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("4"), TODAY);

        reserve.release(holds);

        assertThat(reservedIn(key)).isEqualTo(Quantity.zero(EA));
        assertThat(segments.find(key).orElseThrow().available()).isEqualTo(qty("10"));
    }

    /** Committing clears the hold only; on-hand leaves through a posted goods issue. */
    @Test
    void committingClearsTheHoldWithoutChangingOnHand() {
        StockSegmentKey key = seed(BIN_A, null, "10");
        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("4"), TODAY);

        reserve.commit(holds);

        assertThat(reservedIn(key)).isEqualTo(Quantity.zero(EA));
        assertThat(segments.find(key).orElseThrow().onHand()).isEqualTo(qty("10"));
    }

    @Test
    void theAllocationSumsToExactlyWhatWasAsked() {
        seed(BIN_A, batch("B-1", TODAY.plusDays(1)), "4");
        seed(BIN_B, batch("B-2", TODAY.plusDays(2)), "4");

        List<SegmentHold> holds = reserve.allocate(SKU, PLANT, qty("7"), TODAY);

        assertThat(holds.stream().map(SegmentHold::quantity).reduce(Quantity.zero(EA), Quantity::plus))
                .isEqualTo(qty("7"));
    }
}
