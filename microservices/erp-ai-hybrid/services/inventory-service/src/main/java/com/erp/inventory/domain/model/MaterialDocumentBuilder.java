package com.erp.inventory.domain.model;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

/**
 * Factory for {@link MaterialDocument} — a document is born valid or not at all,
 * so assembly happens here and every invariant is checked once, on {@link #post()}.
 */
public class MaterialDocumentBuilder {

    private final DocumentNumber number;
    private final MovementType movementType;
    private final List<MaterialDocumentLine> lines = new ArrayList<>();

    private SourceClass sourceClass = SourceClass.MANUAL;
    private ReasonCode reason;
    private String createdBy;
    private String decisionId;
    private Instant postedAt;

    MaterialDocumentBuilder(DocumentNumber number, MovementType movementType) {
        this.number = number;
        this.movementType = movementType;
    }

    public MaterialDocumentBuilder sourceClass(SourceClass sourceClass) {
        this.sourceClass = sourceClass;
        return this;
    }

    public MaterialDocumentBuilder reason(ReasonCode reason) {
        this.reason = reason;
        return this;
    }

    public MaterialDocumentBuilder createdBy(String createdBy) {
        this.createdBy = createdBy;
        return this;
    }

    /** Links the posting back to the AI decision that proposed it (Class C1 / D1). */
    public MaterialDocumentBuilder decisionId(String decisionId) {
        this.decisionId = decisionId;
        return this;
    }

    public MaterialDocumentBuilder postedAt(Instant postedAt) {
        this.postedAt = postedAt;
        return this;
    }

    /** Units into a segment. */
    public MaterialDocumentBuilder debit(StockSegmentKey segment, Quantity quantity) {
        lines.add(new MaterialDocumentLine(segment, quantity, DebitCredit.DEBIT));
        return this;
    }

    /** Units out of a segment. */
    public MaterialDocumentBuilder credit(StockSegmentKey segment, Quantity quantity) {
        lines.add(new MaterialDocumentLine(segment, quantity, DebitCredit.CREDIT));
        return this;
    }

    /** Add a line that already carries its own indicator. */
    public MaterialDocumentBuilder line(MaterialDocumentLine line) {
        lines.add(line);
        return this;
    }

    public MaterialDocument post() {
        return new MaterialDocument(null, number, movementType, sourceClass, reason,
                createdBy, decisionId, postedAt, null, lines);
    }
}
