package com.erp.inventory.domain.model;

/** Raised when a hold or a posting would take more stock than there is (409). */
public class InsufficientStock extends RuntimeException {

    public InsufficientStock(int available, int requested) {
        super("insufficient stock: available=" + available + " requested=" + requested);
    }

    public InsufficientStock(StockSegmentKey segment, Quantity onHand, Quantity requested) {
        super("insufficient stock in " + segment + ": on-hand=" + onHand + " requested=" + requested);
    }

    /** Shortfall across a set of batches — only <em>usable</em> stock counts as available. */
    public InsufficientStock(Quantity available, Quantity requested) {
        super("insufficient usable stock: available=" + available + " requested=" + requested);
    }
}
