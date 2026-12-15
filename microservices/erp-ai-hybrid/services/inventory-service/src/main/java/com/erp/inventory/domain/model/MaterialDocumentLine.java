package com.erp.inventory.domain.model;

/**
 * One line of a material document: how many units moved into or out of one
 * stock segment. The quantity is always positive — {@link DebitCredit} carries
 * the direction.
 */
public record MaterialDocumentLine(StockSegmentKey segment, Quantity quantity, DebitCredit indicator) {

    public MaterialDocumentLine {
        if (segment == null) throw new IllegalArgumentException("segment required");
        if (quantity == null) throw new IllegalArgumentException("quantity required");
        if (indicator == null) throw new IllegalArgumentException("debit/credit indicator required");
    }

    /** The mirrored line used to build a reversal. */
    public MaterialDocumentLine flip() {
        return new MaterialDocumentLine(segment, quantity, indicator.flip());
    }

    public boolean isDebit() { return indicator == DebitCredit.DEBIT; }

    public boolean isCredit() { return indicator == DebitCredit.CREDIT; }
}
