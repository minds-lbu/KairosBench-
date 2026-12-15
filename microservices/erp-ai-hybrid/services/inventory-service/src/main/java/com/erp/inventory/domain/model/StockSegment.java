package com.erp.inventory.domain.model;

/**
 * StockSegment aggregate root — how many units are on hand for one
 * {@link StockSegmentKey}.
 *
 * <p>This is a <b>projection of posted documents</b>, not an independently editable
 * number: nothing outside {@code PostGoodsMovement} should call the mutators. It
 * holds exactly one invariant of its own — the one the ledger cannot express —
 * that physical on-hand never goes negative.
 *
 * <p>{@link #checkCanApply} exists so the posting use case can validate every
 * segment a document touches before mutating any of them, making a posting
 * all-or-nothing in the domain rather than relying on a surrounding transaction.
 */
public class StockSegment {

    private Long id;                    // null until persisted
    private final StockSegmentKey key;
    private Quantity onHand;
    private Quantity reserved;

    private StockSegment(Long id, StockSegmentKey key, Quantity onHand, Quantity reserved) {
        if (key == null) throw new IllegalArgumentException("segment key required");
        if (onHand == null) throw new IllegalArgumentException("on-hand quantity required");
        if (reserved == null) throw new IllegalArgumentException("reserved quantity required");
        if (!onHand.uom().equals(reserved.uom()))
            throw new IllegalArgumentException("on-hand and reserved must share a unit of measure");
        this.id = id;
        this.key = key;
        this.onHand = onHand;
        this.reserved = reserved;
    }

    public static StockSegment empty(StockSegmentKey key, UnitOfMeasure uom) {
        return new StockSegment(null, key, Quantity.zero(uom), Quantity.zero(uom));
    }

    public static StockSegment rehydrate(Long id, StockSegmentKey key, Quantity onHand, Quantity reserved) {
        return new StockSegment(id, key, onHand, reserved);
    }

    /** Validate a delta against the current state without changing anything. */
    public void checkCanApply(SegmentDelta delta) {
        requireSameSegment(delta);
        if (delta.isDecrease() && onHand.isLessThan(delta.magnitude()))
            throw new InsufficientStock(key, onHand, delta.magnitude());
    }

    /** Apply a document's net effect on this segment. */
    public void apply(SegmentDelta delta) {
        checkCanApply(delta);
        onHand = delta.isDecrease() ? onHand.minus(delta.magnitude()) : onHand.plus(delta.magnitude());
    }

    /**
     * Available to promise: on-hand less what is already held, and only when the
     * condition permits use at all. Quarantined or blocked stock is on hand and
     * unavailable at the same time — the entire point of splitting by stock type.
     */
    public Quantity available() {
        if (!countsTowardsAvailability()) return Quantity.zero(onHand.uom());
        return onHand.minus(reserved);
    }

    /** Hold units against availability (order placement). */
    public void hold(Quantity quantity) {
        requireSameUnit(quantity);
        if (available().isLessThan(quantity))
            throw new InsufficientStock(key, available(), quantity);
        reserved = reserved.plus(quantity);
    }

    /** Return a hold to availability (cancellation or TTL expiry). */
    public void releaseHold(Quantity quantity) {
        requireSameUnit(quantity);
        reserved = quantity.isLessThan(reserved) ? reserved.minus(quantity) : Quantity.zero(onHand.uom());
    }

    /**
     * Finalise a hold. Only the reservation is cleared — the on-hand reduction is a
     * posted goods issue, and doing both here would take the units out twice.
     */
    public void commitHold(Quantity quantity) { releaseHold(quantity); }

    /** True iff units here count towards available-to-promise. */
    public boolean countsTowardsAvailability() { return key.stockType().availableForUse(); }

    private void requireSameUnit(Quantity quantity) {
        if (quantity == null) throw new IllegalArgumentException("quantity required");
        if (!onHand.uom().equals(quantity.uom()))
            throw new IllegalArgumentException("unit mismatch: segment is " + onHand.uom()
                    + ", quantity is " + quantity.uom());
    }

    public boolean isEmpty() { return onHand.isZero(); }

    public UnitOfMeasure uom() { return onHand.uom(); }

    public void assignId(Long id) { this.id = id; }

    private void requireSameSegment(SegmentDelta delta) {
        if (delta == null) throw new IllegalArgumentException("delta required");
        if (!key.equals(delta.segment()))
            throw new IllegalArgumentException("delta targets another segment: " + delta.segment() + " != " + key);
        if (!onHand.uom().equals(delta.uom()))
            throw new IllegalArgumentException("unit mismatch: segment is " + onHand.uom() + ", delta is " + delta.uom());
    }

    public Long id() { return id; }
    public StockSegmentKey key() { return key; }
    public Quantity onHand() { return onHand; }
    public Quantity reserved() { return reserved; }

    @Override public String toString() { return key + " = " + onHand + " (" + reserved + " reserved)"; }
}
