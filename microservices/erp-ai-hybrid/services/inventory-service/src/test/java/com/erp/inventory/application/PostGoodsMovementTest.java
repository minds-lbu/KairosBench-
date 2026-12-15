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
 * Outside-in test of the posting use case against in-memory port fakes.
 *
 * <p>This is the use case that replaces direct stock mutation everywhere in the
 * system. Its two load-bearing properties are that stock cannot go negative, and
 * that a document either applies in full or not at all — the domain must hold
 * that on its own, not lean on a surrounding {@code @Transactional}.
 */
class PostGoodsMovementTest {

    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final Sku SKU = new Sku("SKU-900");
    private static final StorageLocation SLOC = new StorageLocation(new Plant("1000"), "0001");
    private static final StorageBin BIN_A = new StorageBin(SLOC, "A-01");
    private static final StorageBin BIN_B = new StorageBin(SLOC, "B-02");
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");

    private Fakes.Segments segments;
    private Fakes.Documents documents;
    private PostGoodsMovement post;

    @BeforeEach
    void setUp() {
        segments = new Fakes.Segments();
        documents = new Fakes.Documents();
        post = new PostGoodsMovement(documents, segments, new Fakes.Numbers(),
                Clock.fixed(NOW, ZoneOffset.UTC));
    }

    private static StockSegmentKey seg(StorageBin bin, StockType type) {
        return StockSegmentKey.of(SKU, bin, type);
    }

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private static MaterialDocumentLine debit(StockSegmentKey k, String amount) {
        return new MaterialDocumentLine(k, qty(amount), DebitCredit.DEBIT);
    }

    private static MaterialDocumentLine credit(StockSegmentKey k, String amount) {
        return new MaterialDocumentLine(k, qty(amount), DebitCredit.CREDIT);
    }

    private static GoodsMovement movement(int code, MaterialDocumentLine... lines) {
        return new GoodsMovement(MovementType.ofCode(code), SourceClass.MANUAL, null,
                "erp-admin", null, List.of(lines));
    }

    private void seed(StockSegmentKey key, String amount) {
        post.post(movement(561, debit(key, amount)));
    }

    private Quantity onHand(StockSegmentKey key) {
        return segments.find(key).map(StockSegment::onHand).orElse(Quantity.zero(EA));
    }

    // ---- posting --------------------------------------------------------

    @Test
    void anInitialEntryCreatesTheSegment() {
        MaterialDocument d = post.post(movement(561, debit(seg(BIN_A, StockType.UNRESTRICTED), "12")));

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("12"));
        assertThat(d.number()).isEqualTo(new DocumentNumber("4900000001"));
        assertThat(d.postedAt()).isEqualTo(NOW);
        assertThat(documents.byNumber(d.number())).isPresent();
    }

    @Test
    void aGoodsIssueDecreasesOnHand() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "12");
        post.post(movement(201, credit(seg(BIN_A, StockType.UNRESTRICTED), "5")));

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("7"));
    }

    @Test
    void aGoodsIssueBeyondOnHandIsRejectedAndLeavesStockUntouched() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "3");

        assertThatThrownBy(() -> post.post(movement(201, credit(seg(BIN_A, StockType.UNRESTRICTED), "4"))))
                .isInstanceOf(InsufficientStock.class);
        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("3"));
        assertThat(documents.all()).hasSize(1);          // only the seed document was written
    }

    @Test
    void aCreditAgainstAnUnknownSegmentIsRejected() {
        assertThatThrownBy(() -> post.post(movement(201, credit(seg(BIN_A, StockType.UNRESTRICTED), "1"))))
                .isInstanceOf(StockSegmentNotFound.class);
    }

    @Test
    void aTransferMovesStockBetweenBinsAndConservesTheTotal() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "12");
        post.post(movement(309,
                credit(seg(BIN_A, StockType.UNRESTRICTED), "4"),
                debit(seg(BIN_B, StockType.UNRESTRICTED), "4")));

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("8"));
        assertThat(onHand(seg(BIN_B, StockType.UNRESTRICTED))).isEqualTo(qty("4"));
    }

    /** The atomicity property: a document applies in full or not at all. */
    @Test
    void aTransferThatWouldOverdrawTheSourceLeavesBothSegmentsUntouched() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "3");
        seed(seg(BIN_B, StockType.UNRESTRICTED), "1");

        assertThatThrownBy(() -> post.post(movement(309,
                credit(seg(BIN_A, StockType.UNRESTRICTED), "5"),
                debit(seg(BIN_B, StockType.UNRESTRICTED), "5"))))
                .isInstanceOf(InsufficientStock.class);

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("3"));
        assertThat(onHand(seg(BIN_B, StockType.UNRESTRICTED))).isEqualTo(qty("1"));
    }

    @Test
    void blockingStockMovesUnitsOutOfAvailability() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "10");
        post.post(new GoodsMovement(MovementType.ofCode(350), SourceClass.C1,
                new ReasonCode("COLD-CHAIN-EXCURSION"), "svc-iot", "decision-42",
                List.of(credit(seg(BIN_A, StockType.UNRESTRICTED), "6"),
                        debit(seg(BIN_A, StockType.BLOCKED), "6"))));

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("4"));
        assertThat(onHand(seg(BIN_A, StockType.BLOCKED))).isEqualTo(qty("6"));
    }

    // ---- provenance -----------------------------------------------------

    @Test
    void thePostingRecordsWhichRequestClassAndDecisionCausedIt() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "10");
        MaterialDocument d = post.post(new GoodsMovement(MovementType.ofCode(702), SourceClass.C1,
                new ReasonCode("SHRINKAGE"), "svc-iot", "decision-7",
                List.of(credit(seg(BIN_A, StockType.UNRESTRICTED), "1"))));

        assertThat(d.sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(d.decisionId()).contains("decision-7");
        assertThat(d.reason()).contains(new ReasonCode("SHRINKAGE"));
    }

    // ---- reversal -------------------------------------------------------

    @Test
    void reversingAPostingRestoresThePreviousQuantities() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "12");
        MaterialDocument issue = post.post(movement(201, credit(seg(BIN_A, StockType.UNRESTRICTED), "5")));
        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("7"));

        MaterialDocument reversal = post.reverse(issue.number(), "erp-admin");

        assertThat(onHand(seg(BIN_A, StockType.UNRESTRICTED))).isEqualTo(qty("12"));
        assertThat(reversal.reversalOf()).contains(issue.number());
        assertThat(documents.byNumber(reversal.number())).isPresent();
    }

    @Test
    void reversingAnUnknownDocumentIsRejected() {
        assertThatThrownBy(() -> post.reverse(new DocumentNumber("nope"), "erp-admin"))
                .isInstanceOf(MaterialDocumentNotFound.class);
    }

    @Test
    void aDocumentCannotBeReversedTwice() {
        seed(seg(BIN_A, StockType.UNRESTRICTED), "12");
        MaterialDocument issue = post.post(movement(201, credit(seg(BIN_A, StockType.UNRESTRICTED), "5")));
        MaterialDocument reversal = post.reverse(issue.number(), "erp-admin");

        assertThatThrownBy(() -> post.reverse(reversal.number(), "erp-admin"))
                .isInstanceOf(InvalidMaterialDocument.class);
    }

}
