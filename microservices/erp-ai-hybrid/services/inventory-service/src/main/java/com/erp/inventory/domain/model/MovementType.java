package com.erp.inventory.domain.model;

import java.util.Arrays;
import java.util.Map;
import java.util.Optional;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * The movement-type catalogue — the coded vocabulary of what can happen to stock.
 *
 * <p>Kept to the minimum set the testbed can actually produce: seeding, receiving,
 * shipping, transferring, the two cold-chain stock-type transitions, and the two
 * physical-inventory differences that the C0/C1 actuation path posts.
 */
public enum MovementType {

    /** Initial stock entry — used by seeding. */
    INITIAL_ENTRY(561, MovementDirection.RECEIPT, false, null, null),
    /** Goods receipt against a purchase. */
    GOODS_RECEIPT(101, MovementDirection.RECEIPT, false, null, null),
    /** Goods issue to consumption — a shipment leaving. */
    GOODS_ISSUE(201, MovementDirection.ISSUE, false, null, null),
    /** Free transfer: another bin, another batch, same condition. */
    RECLASSIFY(309, MovementDirection.TRANSFER, false, null, null),
    /** Release from quality inspection back into unrestricted stock. */
    RELEASE_FROM_INSPECTION(321, MovementDirection.TRANSFER, false,
            StockType.QUALITY_INSPECTION, StockType.UNRESTRICTED),
    /** Quarantine unrestricted stock pending inspection — the cold-chain excursion path. */
    QUARANTINE_STOCK(322, MovementDirection.TRANSFER, true,
            StockType.UNRESTRICTED, StockType.QUALITY_INSPECTION),
    /** Block stock outright — a recall or a failed inspection. */
    BLOCK_STOCK(350, MovementDirection.TRANSFER, true,
            StockType.UNRESTRICTED, StockType.BLOCKED),
    /** Scrapping: write stock off from whatever condition it is in. */
    SCRAP(551, MovementDirection.ISSUE, true, null, null),
    /** Physical-inventory surplus: more was counted than the book showed. */
    PI_SURPLUS(701, MovementDirection.RECEIPT, true, null, null),
    /** Physical-inventory loss: less was counted than the book showed (shrinkage). */
    PI_LOSS(702, MovementDirection.ISSUE, true, null, null);

    private static final Map<Integer, MovementType> BY_CODE =
            Arrays.stream(values()).collect(Collectors.toMap(MovementType::code, Function.identity()));

    private final int code;
    private final MovementDirection direction;
    private final boolean requiresReason;
    private final StockType creditFrom;
    private final StockType debitTo;

    MovementType(int code, MovementDirection direction, boolean requiresReason,
                 StockType creditFrom, StockType debitTo) {
        this.code = code;
        this.direction = direction;
        this.requiresReason = requiresReason;
        this.creditFrom = creditFrom;
        this.debitTo = debitTo;
    }

    public static MovementType ofCode(int code) {
        MovementType t = BY_CODE.get(code);
        if (t == null) throw new IllegalArgumentException("unknown movement type: " + code);
        return t;
    }

    public int code() { return code; }

    public MovementDirection direction() { return direction; }

    /** True for movements that record a deviation — those must say why. */
    public boolean requiresReason() { return requiresReason; }

    /** The stock type this movement must take units out of, if constrained. */
    public Optional<StockType> creditFrom() { return Optional.ofNullable(creditFrom); }

    /** The stock type this movement must put units into, if constrained. */
    public Optional<StockType> debitTo() { return Optional.ofNullable(debitTo); }

    @Override public String toString() { return code + " (" + name() + ")"; }
}
