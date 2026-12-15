package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.Instant;

import static org.assertj.core.api.Assertions.*;

/**
 * The count document — the artefact behind {@code FLAG_FOR_COUNT}.
 *
 * <p>It is the honest answer to a divergence the decision procedure will not adjust
 * blind: freeze what the book says, have someone count, and post the difference as
 * a coded surplus or loss. The book figure is captured at open time so the variance
 * is against what was believed then, not against whatever stock did afterwards.
 */
class PhysicalInventoryDocumentTest {

    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final StockSegmentKey SEGMENT = StockSegmentKey.of(new Sku("SKU-900"),
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "A-01"),
            StockType.UNRESTRICTED);
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private PhysicalInventoryDocument open(String book) {
        return PhysicalInventoryDocument.open(new DocumentNumber("PI-0001"), SEGMENT, qty(book),
                new ReasonCode("IOT-DIVERGENCE"), SourceClass.C1, "decision-7", "svc-iot", NOW);
    }

    @Test
    void openingFreezesTheBookQuantity() {
        PhysicalInventoryDocument d = open("12");
        assertThat(d.status()).isEqualTo(PhysicalInventoryStatus.OPEN);
        assertThat(d.bookQuantity()).isEqualTo(qty("12"));
        assertThat(d.countedQuantity()).isEmpty();
        assertThat(d.sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(d.decisionId()).contains("decision-7");
    }

    @Test
    void recordingACountMovesTheDocumentToCounted() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("11"), "operator", NOW.plusSeconds(600));

        assertThat(d.status()).isEqualTo(PhysicalInventoryStatus.COUNTED);
        assertThat(d.countedQuantity()).contains(qty("11"));
        assertThat(d.countedBy()).contains("operator");
    }

    @Test
    void aCountBelowBookIsALoss() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("11"), "operator", NOW);

        SegmentDelta variance = d.variance();
        assertThat(variance.segment()).isEqualTo(SEGMENT);
        assertThat(variance.isDecrease()).isTrue();
        assertThat(variance.magnitude()).isEqualTo(qty("1"));
    }

    @Test
    void aCountAboveBookIsASurplus() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("14"), "operator", NOW);

        assertThat(d.variance().isIncrease()).isTrue();
        assertThat(d.variance().magnitude()).isEqualTo(qty("2"));
    }

    @Test
    void aCountMatchingBookHasNoVariance() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("12"), "operator", NOW);

        assertThat(d.variance().amount()).isEqualByComparingTo(BigDecimal.ZERO);
        assertThat(d.variance().isIncrease()).isFalse();
        assertThat(d.variance().isDecrease()).isFalse();
    }

    @Test
    void theVarianceIsNotKnownUntilTheCountIsRecorded() {
        assertThatThrownBy(() -> open("12").variance()).isInstanceOf(IllegalCountState.class);
    }

    @Test
    void aDocumentCannotBeCountedTwice() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("11"), "operator", NOW);
        assertThatThrownBy(() -> d.recordCount(qty("10"), "operator", NOW))
                .isInstanceOf(IllegalCountState.class);
    }

    @Test
    void theCountMustBeInTheBookQuantitysUnit() {
        PhysicalInventoryDocument d = open("12");
        assertThatThrownBy(() -> d.recordCount(Quantity.of("11", new UnitOfMeasure("BOX")), "operator", NOW))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void postingRecordsTheDifferenceDocumentAndClosesTheCount() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("11"), "operator", NOW);
        d.markPosted(new DocumentNumber("4900000009"));

        assertThat(d.status()).isEqualTo(PhysicalInventoryStatus.POSTED);
        assertThat(d.differenceDocument()).contains(new DocumentNumber("4900000009"));
    }

    @Test
    void anUncountedDocumentCannotBePosted() {
        assertThatThrownBy(() -> open("12").markPosted(new DocumentNumber("4900000009")))
                .isInstanceOf(IllegalCountState.class);
    }

    @Test
    void aPostedDocumentIsClosed() {
        PhysicalInventoryDocument d = open("12");
        d.recordCount(qty("11"), "operator", NOW);
        d.markPosted(new DocumentNumber("4900000009"));

        assertThatThrownBy(() -> d.recordCount(qty("10"), "operator", NOW))
                .isInstanceOf(IllegalCountState.class);
        assertThatThrownBy(() -> d.markPosted(new DocumentNumber("4900000010")))
                .isInstanceOf(IllegalCountState.class);
    }
}
