package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.time.Instant;

import static org.assertj.core.api.Assertions.*;

/**
 * The material document — the aggregate that replaces direct stock mutation.
 * Quantity is a projection of posted documents, so every invariant that keeps
 * the ledger honest lives here: balance, direction, reason codes, and the fact
 * that a posted document is immutable and can only be undone by a reversal.
 */
class MaterialDocumentTest {

    private static final Sku SKU = new Sku("SKU-900");
    private static final UnitOfMeasure EA = new UnitOfMeasure("EA");
    private static final StorageBin BIN_A =
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "A-01");
    private static final StorageBin BIN_B =
            new StorageBin(new StorageLocation(new Plant("1000"), "0001"), "B-02");
    private static final Instant NOW = Instant.parse("2026-08-02T10:00:00Z");

    private static StockSegmentKey seg(StorageBin bin, StockType type) {
        return StockSegmentKey.of(SKU, bin, type);
    }

    private static Quantity qty(String amount) { return Quantity.of(amount, EA); }

    private static MaterialDocumentBuilder doc(int code) {
        return MaterialDocument.builder(new DocumentNumber("4900000001"), MovementType.ofCode(code))
                .sourceClass(SourceClass.MANUAL)
                .createdBy("erp-admin")
                .postedAt(NOW);
    }

    // ---- direction ------------------------------------------------------

    @Test
    void aReceiptDocumentDebitsEveryLine() {
        MaterialDocument d = doc(561)
                .debit(seg(BIN_A, StockType.UNRESTRICTED), qty("12"))
                .post();
        assertThat(d.lines()).hasSize(1);
        assertThat(d.lines().get(0).indicator()).isEqualTo(DebitCredit.DEBIT);
        assertThat(d.movementType().code()).isEqualTo(561);
    }

    @Test
    void aReceiptDocumentRejectsACreditLine() {
        assertThatThrownBy(() -> doc(561).credit(seg(BIN_A, StockType.UNRESTRICTED), qty("1")).post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("RECEIPT");
    }

    @Test
    void anIssueDocumentRejectsADebitLine() {
        assertThatThrownBy(() -> doc(201).debit(seg(BIN_A, StockType.UNRESTRICTED), qty("1")).post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("ISSUE");
    }

    @Test
    void aDocumentNeedsAtLeastOneLine() {
        assertThatThrownBy(() -> doc(561).post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("at least one line");
    }

    // ---- transfers ------------------------------------------------------

    @Test
    void aTransferMovesStockBetweenBinsAndBalances() {
        MaterialDocument d = doc(309)
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("4"))
                .debit(seg(BIN_B, StockType.UNRESTRICTED), qty("4"))
                .post();
        assertThat(d.netEffect()).containsExactlyInAnyOrder(
                new SegmentDelta(seg(BIN_A, StockType.UNRESTRICTED), qty("4").amount().negate(), EA),
                new SegmentDelta(seg(BIN_B, StockType.UNRESTRICTED), qty("4").amount(), EA));
    }

    @Test
    void anUnbalancedTransferIsRejected() {
        assertThatThrownBy(() -> doc(309)
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("4"))
                .debit(seg(BIN_B, StockType.UNRESTRICTED), qty("3"))
                .post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("balance");
    }

    @Test
    void aTransferNeedsBothSides() {
        assertThatThrownBy(() -> doc(309).credit(seg(BIN_A, StockType.UNRESTRICTED), qty("4")).post())
                .isInstanceOf(InvalidMaterialDocument.class);
    }

    @Test
    void blockingStockMustCreditUnrestrictedAndDebitBlocked() {
        MaterialDocument d = doc(350)
                .reason(new ReasonCode("COLD-CHAIN-EXCURSION"))
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("6"))
                .debit(seg(BIN_A, StockType.BLOCKED), qty("6"))
                .post();
        assertThat(d.reason()).contains(new ReasonCode("COLD-CHAIN-EXCURSION"));
    }

    @Test
    void blockingStockRejectsTheWrongStockTypes() {
        assertThatThrownBy(() -> doc(350)
                .reason(new ReasonCode("X"))
                .credit(seg(BIN_A, StockType.QUALITY_INSPECTION), qty("6"))
                .debit(seg(BIN_A, StockType.BLOCKED), qty("6"))
                .post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("UNRESTRICTED");
    }

    // ---- reason codes ---------------------------------------------------

    @Test
    void aPhysicalInventoryLossRequiresAReasonCode() {
        assertThatThrownBy(() -> doc(702).credit(seg(BIN_A, StockType.UNRESTRICTED), qty("1")).post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("reason");
    }

    @Test
    void aPhysicalInventoryLossPostsWithAReasonCode() {
        MaterialDocument d = doc(702)
                .reason(new ReasonCode("SHRINKAGE"))
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("1"))
                .post();
        assertThat(d.reason()).contains(new ReasonCode("SHRINKAGE"));
    }

    // ---- provenance -----------------------------------------------------

    @Test
    void aDocumentRecordsWhichRequestClassCausedIt() {
        MaterialDocument d = doc(702)
                .sourceClass(SourceClass.C1)
                .decisionId("decision-42")
                .reason(new ReasonCode("SHRINKAGE"))
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("1"))
                .post();
        assertThat(d.sourceClass()).isEqualTo(SourceClass.C1);
        assertThat(d.decisionId()).contains("decision-42");
    }

    // ---- immutability and reversal --------------------------------------

    @Test
    void aPostedDocumentIsImmutable() {
        MaterialDocument d = doc(561).debit(seg(BIN_A, StockType.UNRESTRICTED), qty("12")).post();
        assertThatThrownBy(() -> d.lines().add(d.lines().get(0)))
                .isInstanceOf(UnsupportedOperationException.class);
    }

    @Test
    void aReversalMirrorsEveryLineAndPointsAtTheOriginal() {
        MaterialDocument original = doc(561).debit(seg(BIN_A, StockType.UNRESTRICTED), qty("12")).post();
        MaterialDocument reversal = original.reverse(new DocumentNumber("4900000002"), "erp-admin", NOW);

        assertThat(reversal.reversalOf()).contains(original.number());
        assertThat(reversal.lines()).hasSize(1);
        assertThat(reversal.lines().get(0).indicator()).isEqualTo(DebitCredit.CREDIT);
        assertThat(reversal.lines().get(0).quantity()).isEqualTo(qty("12"));
        assertThat(reversal.movementType()).isEqualTo(original.movementType());
        assertThat(reversal.sourceClass()).isEqualTo(original.sourceClass());
    }

    @Test
    void aReversalExactlyUndoesTheOriginalsEffectOnStock() {
        MaterialDocument original = doc(309)
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("4"))
                .debit(seg(BIN_B, StockType.UNRESTRICTED), qty("4"))
                .post();
        MaterialDocument reversal = original.reverse(new DocumentNumber("4900000002"), "erp-admin", NOW);

        assertThat(reversal.netEffect()).containsExactlyInAnyOrder(
                new SegmentDelta(seg(BIN_A, StockType.UNRESTRICTED), qty("4").amount(), EA),
                new SegmentDelta(seg(BIN_B, StockType.UNRESTRICTED), qty("4").amount().negate(), EA));
    }

    @Test
    void aReversalOfAStockTypeTransferSwapsTheConstrainedDirections() {
        MaterialDocument block = doc(350)
                .reason(new ReasonCode("COLD-CHAIN-EXCURSION"))
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("6"))
                .debit(seg(BIN_A, StockType.BLOCKED), qty("6"))
                .post();
        MaterialDocument reversal = block.reverse(new DocumentNumber("4900000002"), "erp-admin", NOW);

        // unblocking: the constrained source/target swap, so the mirrored lines stay legal
        assertThat(reversal.lines()).extracting(MaterialDocumentLine::indicator)
                .containsExactly(DebitCredit.DEBIT, DebitCredit.CREDIT);
    }

    @Test
    void aReversalCannotItselfBeReversed() {
        MaterialDocument original = doc(561).debit(seg(BIN_A, StockType.UNRESTRICTED), qty("12")).post();
        MaterialDocument reversal = original.reverse(new DocumentNumber("4900000002"), "erp-admin", NOW);

        assertThatThrownBy(() -> reversal.reverse(new DocumentNumber("4900000003"), "erp-admin", NOW))
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("reversal");
    }

    // ---- net effect -----------------------------------------------------

    @Test
    void multipleLinesOnOneSegmentNetOut() {
        MaterialDocument d = doc(561)
                .debit(seg(BIN_A, StockType.UNRESTRICTED), qty("5"))
                .debit(seg(BIN_A, StockType.UNRESTRICTED), qty("7"))
                .post();
        assertThat(d.netEffect()).containsExactly(
                new SegmentDelta(seg(BIN_A, StockType.UNRESTRICTED), qty("12").amount(), EA));
    }

    @Test
    void linesForOneSegmentMustShareAUnitOfMeasure() {
        assertThatThrownBy(() -> doc(561)
                .debit(seg(BIN_A, StockType.UNRESTRICTED), Quantity.of("5", EA))
                .debit(seg(BIN_A, StockType.UNRESTRICTED), Quantity.of("7", new UnitOfMeasure("BOX")))
                .post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("unit");
    }

    @Test
    void aLineQuantityMustBePositive() {
        assertThatThrownBy(() -> doc(561).debit(seg(BIN_A, StockType.UNRESTRICTED), qty("0")).post())
                .isInstanceOf(InvalidMaterialDocument.class)
                .hasMessageContaining("> 0");
    }

    @Test
    void listsWhichSegmentsItDecreases() {
        MaterialDocument d = doc(309)
                .credit(seg(BIN_A, StockType.UNRESTRICTED), qty("4"))
                .debit(seg(BIN_B, StockType.UNRESTRICTED), qty("4"))
                .post();
        assertThat(d.netEffect()).filteredOn(SegmentDelta::isDecrease)
                .extracting(SegmentDelta::segment)
                .containsExactly(seg(BIN_A, StockType.UNRESTRICTED));
    }
}
