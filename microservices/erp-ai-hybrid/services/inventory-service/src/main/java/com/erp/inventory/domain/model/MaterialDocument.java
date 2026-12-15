package com.erp.inventory.domain.model;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * MaterialDocument aggregate root — the record of a stock movement, and the only
 * way stock changes.
 *
 * <p>This is the inheritance from S/4HANA, NetSuite and D365 that the whole design
 * turns on: <b>you do not mutate stock, you post a document</b>. On-hand quantity is
 * a projection of posted documents ({@link StockSegment}), so every change is
 * attributable to a movement type, a reason code, a caller and a request class, and
 * every change can be undone by a {@link #reverse} rather than by another edit.
 *
 * <p>A document is immutable once posted. All invariants are enforced at construction,
 * so an invalid document cannot exist: direction matches the movement type, transfers
 * balance, deviations carry a reason, and constrained stock-type transitions move
 * between the declared types.
 */
public class MaterialDocument {

    private Long id;                                // null until persisted
    private final DocumentNumber number;
    private final MovementType movementType;
    private final SourceClass sourceClass;
    private final ReasonCode reason;                // nullable
    private final String createdBy;
    private final String decisionId;                // nullable — links to the AI decision that proposed it
    private final Instant postedAt;
    private final DocumentNumber reversalOf;        // nullable
    private final List<MaterialDocumentLine> lines;

    MaterialDocument(Long id, DocumentNumber number, MovementType movementType, SourceClass sourceClass,
                     ReasonCode reason, String createdBy, String decisionId, Instant postedAt,
                     DocumentNumber reversalOf, List<MaterialDocumentLine> lines) {
        if (number == null) throw new InvalidMaterialDocument("document number required");
        if (movementType == null) throw new InvalidMaterialDocument("movement type required");
        if (sourceClass == null) throw new InvalidMaterialDocument("source class required");
        if (createdBy == null || createdBy.isBlank()) throw new InvalidMaterialDocument("createdBy required");
        if (postedAt == null) throw new InvalidMaterialDocument("posting timestamp required");
        if (lines == null || lines.isEmpty())
            throw new InvalidMaterialDocument("a document must have at least one line");

        this.id = id;
        this.number = number;
        this.movementType = movementType;
        this.sourceClass = sourceClass;
        this.reason = reason;
        this.createdBy = createdBy;
        this.decisionId = decisionId;
        this.postedAt = postedAt;
        this.reversalOf = reversalOf;
        this.lines = List.copyOf(lines);

        validate();
    }

    public static MaterialDocumentBuilder builder(DocumentNumber number, MovementType movementType) {
        return new MaterialDocumentBuilder(number, movementType);
    }

    public static MaterialDocument rehydrate(Long id, DocumentNumber number, MovementType movementType,
                                             SourceClass sourceClass, ReasonCode reason, String createdBy,
                                             String decisionId, Instant postedAt, DocumentNumber reversalOf,
                                             List<MaterialDocumentLine> lines) {
        return new MaterialDocument(id, number, movementType, sourceClass, reason, createdBy,
                decisionId, postedAt, reversalOf, lines);
    }

    // ---- invariants -----------------------------------------------------

    private void validate() {
        for (MaterialDocumentLine l : lines) {
            if (!l.quantity().isPositive())
                throw new InvalidMaterialDocument("line quantity must be > 0: " + l.quantity());
        }
        if (movementType.requiresReason() && reason == null)
            throw new InvalidMaterialDocument("movement " + movementType.code() + " requires a reason code");

        requireConsistentUnitsPerSegment();

        switch (effectiveDirection()) {
            case RECEIPT -> requireAll(MaterialDocumentLine::isDebit,
                    "a RECEIPT document may only contain debit lines");
            case ISSUE -> requireAll(MaterialDocumentLine::isCredit,
                    "an ISSUE document may only contain credit lines");
            case TRANSFER -> requireBalancedTransfer();
        }
        requireDeclaredStockTypes();
    }

    /** A reversal moves stock the opposite way to the movement type it mirrors. */
    private MovementDirection effectiveDirection() {
        return isReversal() ? movementType.direction().inverse() : movementType.direction();
    }

    private void requireAll(java.util.function.Predicate<MaterialDocumentLine> rule, String message) {
        if (!lines.stream().allMatch(rule)) throw new InvalidMaterialDocument(message);
    }

    private void requireConsistentUnitsPerSegment() {
        Map<StockSegmentKey, UnitOfMeasure> seen = new LinkedHashMap<>();
        for (MaterialDocumentLine l : lines) {
            UnitOfMeasure existing = seen.putIfAbsent(l.segment(), l.quantity().uom());
            if (existing != null && !existing.equals(l.quantity().uom()))
                throw new InvalidMaterialDocument(
                        "lines for segment " + l.segment() + " must share a unit of measure: "
                                + existing + " vs " + l.quantity().uom());
        }
    }

    private void requireBalancedTransfer() {
        if (lines.stream().noneMatch(MaterialDocumentLine::isDebit)
                || lines.stream().noneMatch(MaterialDocumentLine::isCredit))
            throw new InvalidMaterialDocument("a transfer must balance: it needs both a debit and a credit line");

        Map<UnitOfMeasure, BigDecimal> perUnit = new LinkedHashMap<>();
        for (MaterialDocumentLine l : lines) {
            BigDecimal signed = l.isDebit() ? l.quantity().amount() : l.quantity().amount().negate();
            perUnit.merge(l.quantity().uom(), signed, BigDecimal::add);
        }
        for (Map.Entry<UnitOfMeasure, BigDecimal> e : perUnit.entrySet()) {
            if (e.getValue().signum() != 0)
                throw new InvalidMaterialDocument("a transfer must balance per unit of measure; "
                        + e.getKey() + " is out by " + e.getValue().toPlainString());
        }
    }

    /**
     * Stock-type transitions such as 350 (block) and 321 (release) name the condition
     * they take from and the one they put into. On a reversal the two swap, so
     * unblocking stays legal without a second movement type.
     */
    private void requireDeclaredStockTypes() {
        Optional<StockType> from = isReversal() ? movementType.debitTo() : movementType.creditFrom();
        Optional<StockType> to = isReversal() ? movementType.creditFrom() : movementType.debitTo();

        from.ifPresent(expected -> {
            for (MaterialDocumentLine l : lines) {
                if (l.isCredit() && l.segment().stockType() != expected)
                    throw new InvalidMaterialDocument("movement " + movementType.code() + " must credit "
                            + expected + " stock, got " + l.segment().stockType());
            }
        });
        to.ifPresent(expected -> {
            for (MaterialDocumentLine l : lines) {
                if (l.isDebit() && l.segment().stockType() != expected)
                    throw new InvalidMaterialDocument("movement " + movementType.code() + " must debit "
                            + expected + " stock, got " + l.segment().stockType());
            }
        });
    }

    // ---- behaviour ------------------------------------------------------

    /**
     * The signed net change this document makes to each stock segment, in the unit
     * the lines were posted in. Multiple lines against one segment net out, so the
     * posting service sees one delta per segment and cannot double-apply.
     */
    public List<SegmentDelta> netEffect() {
        Map<StockSegmentKey, BigDecimal> amounts = new LinkedHashMap<>();
        Map<StockSegmentKey, UnitOfMeasure> units = new LinkedHashMap<>();
        for (MaterialDocumentLine l : lines) {
            BigDecimal signed = l.isDebit() ? l.quantity().amount() : l.quantity().amount().negate();
            amounts.merge(l.segment(), signed, BigDecimal::add);
            units.putIfAbsent(l.segment(), l.quantity().uom());
        }
        List<SegmentDelta> deltas = new ArrayList<>(amounts.size());
        amounts.forEach((segment, amount) -> deltas.add(new SegmentDelta(segment, amount, units.get(segment))));
        return List.copyOf(deltas);
    }

    /**
     * The counter-document that exactly undoes this one. Every line is mirrored and
     * the movement type is kept, so the audit trail names the original movement
     * rather than hiding the correction behind a different code.
     */
    public MaterialDocument reverse(DocumentNumber reversalNumber, String reversedBy, Instant at) {
        if (isReversal())
            throw new InvalidMaterialDocument("a reversal cannot itself be reversed: " + number);
        List<MaterialDocumentLine> mirrored = lines.stream().map(MaterialDocumentLine::flip).toList();
        return new MaterialDocument(null, reversalNumber, movementType, sourceClass, reason,
                reversedBy, decisionId, at, number, mirrored);
    }

    public boolean isReversal() { return reversalOf != null; }

    public void assignId(Long id) { this.id = id; }

    // ---- accessors ------------------------------------------------------

    public Long id() { return id; }
    public DocumentNumber number() { return number; }
    public MovementType movementType() { return movementType; }
    public SourceClass sourceClass() { return sourceClass; }
    public Optional<ReasonCode> reason() { return Optional.ofNullable(reason); }
    public String createdBy() { return createdBy; }
    public Optional<String> decisionId() { return Optional.ofNullable(decisionId); }
    public Instant postedAt() { return postedAt; }
    public Optional<DocumentNumber> reversalOf() { return Optional.ofNullable(reversalOf); }
    public List<MaterialDocumentLine> lines() { return lines; }

    @Override public String toString() {
        return "MaterialDocument[" + number + " " + movementType + " by " + sourceClass
                + ", " + lines.size() + " lines]";
    }
}
