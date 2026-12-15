package com.erp.inventory.domain.service;

import com.erp.inventory.domain.model.*;
import org.junit.jupiter.api.Test;

import java.time.LocalDate;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * First-expiry-first-out picking.
 *
 * <p>The tie-break on batch number is not cosmetic: an allocator that resolves equal
 * expiry dates arbitrarily makes two runs of the same benchmark pick different
 * batches, and every downstream number stops being reproducible.
 */
class FefoAllocatorTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final LocalDate TODAY = LocalDate.of(2026, 8, 2);
    private static final LocalDate MADE = LocalDate.of(2026, 7, 1);

    private final FefoAllocator allocator = new FefoAllocator();

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private static Batch batch(String number, LocalDate expiresOn) {
        return Batch.create(SKU, new BatchNumber(number), MADE, expiresOn);
    }

    private static BatchStock stock(Batch batch, String available) {
        return new BatchStock(batch, qty(available));
    }

    // ---- ordering -------------------------------------------------------

    @Test
    void picksFromTheEarliestExpiringBatchFirst() {
        List<BatchAllocation> picked = allocator.allocate(qty("4"), List.of(
                stock(batch("B-LATE", TODAY.plusDays(30)), "10"),
                stock(batch("B-SOON", TODAY.plusDays(3)), "10")), TODAY);

        assertThat(picked).containsExactly(
                new BatchAllocation(new BatchNumber("B-SOON"), qty("4")));
    }

    @Test
    void spillsOntoTheNextBatchWhenTheFirstIsShort() {
        List<BatchAllocation> picked = allocator.allocate(qty("12"), List.of(
                stock(batch("B-LATE", TODAY.plusDays(30)), "10"),
                stock(batch("B-SOON", TODAY.plusDays(3)), "5")), TODAY);

        assertThat(picked).containsExactly(
                new BatchAllocation(new BatchNumber("B-SOON"), qty("5")),
                new BatchAllocation(new BatchNumber("B-LATE"), qty("7")));
    }

    @Test
    void equalExpiryDatesBreakDeterministicallyByBatchNumber() {
        LocalDate same = TODAY.plusDays(10);
        List<BatchAllocation> picked = allocator.allocate(qty("5"), List.of(
                stock(batch("B-2", same), "10"),
                stock(batch("B-1", same), "10")), TODAY);

        assertThat(picked).containsExactly(new BatchAllocation(new BatchNumber("B-1"), qty("5")));
    }

    // ---- usability ------------------------------------------------------

    @Test
    void skipsExpiredBatchesEvenThoughTheyExpireEarliest() {
        List<BatchAllocation> picked = allocator.allocate(qty("3"), List.of(
                stock(batch("B-EXPIRED", TODAY.minusDays(1)), "10"),
                stock(batch("B-GOOD", TODAY.plusDays(30)), "10")), TODAY);

        assertThat(picked).containsExactly(new BatchAllocation(new BatchNumber("B-GOOD"), qty("3")));
    }

    @Test
    void picksABatchOnItsExpiryDate() {
        List<BatchAllocation> picked = allocator.allocate(qty("3"), List.of(
                stock(batch("B-TODAY", TODAY), "10")), TODAY);

        assertThat(picked).containsExactly(new BatchAllocation(new BatchNumber("B-TODAY"), qty("3")));
    }

    @Test
    void skipsBatchesThatAreNotUnrestricted() {
        Batch quarantined = batch("B-QUARANTINED", TODAY.plusDays(1));
        quarantined.quarantine(new ReasonCode("COLD-CHAIN-EXCURSION"));
        Batch blocked = batch("B-BLOCKED", TODAY.plusDays(2));
        blocked.block(new ReasonCode("RECALL"));

        List<BatchAllocation> picked = allocator.allocate(qty("3"), List.of(
                stock(quarantined, "10"),
                stock(blocked, "10"),
                stock(batch("B-GOOD", TODAY.plusDays(30)), "10")), TODAY);

        assertThat(picked).containsExactly(new BatchAllocation(new BatchNumber("B-GOOD"), qty("3")));
    }

    @Test
    void skipsBatchesWithNoStockLeft() {
        List<BatchAllocation> picked = allocator.allocate(qty("3"), List.of(
                stock(batch("B-EMPTY", TODAY.plusDays(1)), "0"),
                stock(batch("B-GOOD", TODAY.plusDays(30)), "10")), TODAY);

        assertThat(picked).containsExactly(new BatchAllocation(new BatchNumber("B-GOOD"), qty("3")));
    }

    // ---- shortfall ------------------------------------------------------

    @Test
    void aShortfallAcrossAllUsableBatchesIsRejected() {
        assertThatThrownBy(() -> allocator.allocate(qty("20"), List.of(
                stock(batch("B-1", TODAY.plusDays(3)), "5"),
                stock(batch("B-2", TODAY.plusDays(9)), "6")), TODAY))
                .isInstanceOf(InsufficientStock.class);
    }

    @Test
    void unusableStockDoesNotCountTowardsTheRequirement() {
        Batch quarantined = batch("B-QUARANTINED", TODAY.plusDays(1));
        quarantined.quarantine(new ReasonCode("EXCURSION"));

        assertThatThrownBy(() -> allocator.allocate(qty("8"), List.of(
                stock(quarantined, "100"),
                stock(batch("B-GOOD", TODAY.plusDays(30)), "5")), TODAY))
                .isInstanceOf(InsufficientStock.class);
    }

    @Test
    void noStockAtAllIsAShortfall() {
        assertThatThrownBy(() -> allocator.allocate(qty("1"), List.of(), TODAY))
                .isInstanceOf(InsufficientStock.class);
    }

    // ---- exactness ------------------------------------------------------

    @Test
    void theAllocationSumsToExactlyWhatWasRequired() {
        List<BatchAllocation> picked = allocator.allocate(qty("9"), List.of(
                stock(batch("B-1", TODAY.plusDays(1)), "4"),
                stock(batch("B-2", TODAY.plusDays(2)), "4"),
                stock(batch("B-3", TODAY.plusDays(3)), "4")), TODAY);

        assertThat(picked).hasSize(3);
        assertThat(picked.stream().map(BatchAllocation::quantity).reduce(Quantity.zero(EA), Quantity::plus))
                .isEqualTo(qty("9"));
        assertThat(picked.get(2).quantity()).isEqualTo(qty("1"));   // last batch only partly drawn
    }

    // ---- validation -----------------------------------------------------

    @Test
    void aNonPositiveRequirementIsRejected() {
        assertThatThrownBy(() -> allocator.allocate(qty("0"),
                List.of(stock(batch("B-1", TODAY.plusDays(1)), "4")), TODAY))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void stockInAnotherUnitIsRejected() {
        assertThatThrownBy(() -> allocator.allocate(qty("1"), List.of(
                new BatchStock(batch("B-1", TODAY.plusDays(1)), Quantity.of("4", new UnitOfMeasure("BOX")))), TODAY))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
