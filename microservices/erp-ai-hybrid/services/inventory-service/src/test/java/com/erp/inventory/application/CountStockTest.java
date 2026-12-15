package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.support.Fakes;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;

import static org.assertj.core.api.Assertions.*;

/**
 * Outside-in test of the recount loop — what {@code FLAG_FOR_COUNT} sets in motion.
 *
 * <p>Both C0 and C1 reach this outcome; they differ only in when they choose it. The
 * count itself is neutral machinery, which is what keeps the paired comparison honest.
 */
class CountStockTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final StorageBin BIN =
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "A-01");
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");
    private static final StockSegmentKey SEGMENT =
            StockSegmentKey.of(SKU, BIN, StockType.UNRESTRICTED);

    private Fakes.Segments segments;
    private Fakes.Documents documents;
    private Fakes.CountStore counts;
    private PostGoodsMovement posting;
    private CountStock countStock;

    @BeforeEach
    void setUp() {
        segments = new Fakes.Segments();
        documents = new Fakes.Documents();
        counts = new Fakes.CountStore();
        Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);
        posting = new PostGoodsMovement(documents, segments, new Fakes.Numbers(), clock);
        countStock = new CountStock(counts, segments, posting, new Fakes.Numbers(), clock);
    }

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private void seedStock(String units) {
        posting.post(new GoodsMovement(MovementType.ofCode(561), SourceClass.MANUAL, null, "seed", null,
                List.of(new MaterialDocumentLine(SEGMENT, qty(units), DebitCredit.DEBIT))));
    }

    private Quantity onHand() {
        return segments.find(SEGMENT).map(StockSegment::onHand).orElse(Quantity.zero(EA));
    }

    private PhysicalInventoryDocument openCount() {
        return countStock.open(SEGMENT, new ReasonCode("IOT-DIVERGENCE"), SourceClass.C1, "decision-7", "svc-iot");
    }

    private MaterialDocument lastDocument() {
        return documents.all().get(documents.all().size() - 1);
    }

    // ---- opening --------------------------------------------------------

    @Test
    void openingACountFreezesTheCurrentOnHandAsTheBookFigure() {
        seedStock("12");

        PhysicalInventoryDocument doc = openCount();

        assertThat(doc.bookQuantity()).isEqualTo(qty("12"));
        assertThat(doc.status()).isEqualTo(PhysicalInventoryStatus.OPEN);
        assertThat(doc.sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(doc.decisionId()).contains("decision-7");
        assertThat(counts.byNumber(doc.number())).isPresent();
    }

    @Test
    void openingACountDoesNotTouchStock() {
        seedStock("12");
        int documentsBefore = documents.all().size();

        openCount();

        assertThat(onHand()).isEqualTo(qty("12"));
        assertThat(documents.all()).hasSize(documentsBefore);
    }

    @Test
    void aCountAgainstAnUnknownSegmentIsRejected() {
        assertThatThrownBy(this::openCount).isInstanceOf(StockSegmentNotFound.class);
    }

    // ---- posting the difference -----------------------------------------

    @Test
    void aCountBelowBookPostsALossAndReducesStock() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();

        PhysicalInventoryDocument posted = countStock.recordCount(doc.number(), qty("11"), "operator");

        assertThat(onHand()).isEqualTo(qty("11"));
        assertThat(lastDocument().movementType().code()).isEqualTo(702);
        assertThat(posted.status()).isEqualTo(PhysicalInventoryStatus.POSTED);
        assertThat(posted.differenceDocument()).contains(lastDocument().number());
    }

    @Test
    void aCountAboveBookPostsASurplusAndIncreasesStock() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();

        countStock.recordCount(doc.number(), qty("14"), "operator");

        assertThat(onHand()).isEqualTo(qty("14"));
        assertThat(lastDocument().movementType().code()).isEqualTo(701);
    }

    @Test
    void aCountMatchingBookClosesTheDocumentWithoutPosting() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();
        int documentsBefore = documents.all().size();

        PhysicalInventoryDocument posted = countStock.recordCount(doc.number(), qty("12"), "operator");

        assertThat(documents.all()).hasSize(documentsBefore);
        assertThat(posted.status()).isEqualTo(PhysicalInventoryStatus.POSTED);
        assertThat(posted.differenceDocument()).isEmpty();
        assertThat(onHand()).isEqualTo(qty("12"));
    }

    /** The difference document keeps the count's provenance so the oracle can score it. */
    @Test
    void theDifferencePostingInheritsTheCountsProvenance() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();

        countStock.recordCount(doc.number(), qty("11"), "operator");

        assertThat(lastDocument().sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(lastDocument().decisionId()).contains("decision-7");
        assertThat(lastDocument().reason()).contains(new ReasonCode("IOT-DIVERGENCE"));
    }

    /** Stock moves between opening and counting; the variance is still against the frozen book. */
    @Test
    void theVarianceIsMeasuredAgainstTheFrozenBookNotTheLatestStock() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();
        seedStock("3");                                     // a receipt lands mid-count: on-hand 15

        countStock.recordCount(doc.number(), qty("11"), "operator");

        // variance is 11 − 12 = −1 against the frozen book, so 15 − 1 = 14
        assertThat(onHand()).isEqualTo(qty("14"));
    }

    // ---- lookup and state -----------------------------------------------

    @Test
    void countingAnUnknownDocumentIsRejected() {
        assertThatThrownBy(() -> countStock.recordCount(new DocumentNumber("NOPE"), qty("1"), "operator"))
                .isInstanceOf(PhysicalInventoryNotFound.class);
    }

    @Test
    void aDocumentCannotBeCountedTwice() {
        seedStock("12");
        PhysicalInventoryDocument doc = openCount();
        countStock.recordCount(doc.number(), qty("11"), "operator");

        assertThatThrownBy(() -> countStock.recordCount(doc.number(), qty("10"), "operator"))
                .isInstanceOf(IllegalCountState.class);
    }
}
