package com.erp.inventory.domain.model;

import java.time.LocalDate;
import java.util.Comparator;
import java.util.Optional;

/**
 * Batch aggregate root — the lot a quantity of material came from, and the quality
 * judgement standing over it.
 *
 * <p>Two independent reasons a batch may not be picked, kept independent on purpose:
 * <b>expiry</b> is a date arithmetic fact, and <b>status</b> is a decision someone (or
 * the cold-chain monitor) made. A batch past its date is unusable even while its status
 * is {@code UNRESTRICTED}, and a quarantined batch is unusable even while in date.
 *
 * <p>The aggregate is strict about transitions rather than idempotent: quarantining a
 * quarantined batch throws. The caller is orchestrating a stock posting alongside the
 * status change, and silently accepting a repeat would double-post the movement.
 */
public class Batch {

    /** Deterministic FEFO ordering. Batch number breaks expiry ties so runs are reproducible. */
    public static final Comparator<Batch> BY_EXPIRY_THEN_NUMBER =
            Comparator.comparing(Batch::expiresOn).thenComparing(b -> b.number().value());

    private Long id;                        // null until persisted
    private final Sku sku;
    private final BatchNumber number;
    private final LocalDate manufacturedOn;
    private final LocalDate expiresOn;
    private BatchStatus status;
    private ReasonCode restrictionReason;   // nullable — why it is not unrestricted

    private Batch(Long id, Sku sku, BatchNumber number, LocalDate manufacturedOn, LocalDate expiresOn,
                  BatchStatus status, ReasonCode restrictionReason) {
        if (sku == null) throw new IllegalArgumentException("sku required");
        if (number == null) throw new IllegalArgumentException("batch number required");
        if (manufacturedOn == null) throw new IllegalArgumentException("manufacture date required");
        if (expiresOn == null) throw new IllegalArgumentException("expiry date required");
        if (expiresOn.isBefore(manufacturedOn))
            throw new IllegalArgumentException("expiry " + expiresOn + " precedes manufacture " + manufacturedOn);
        this.id = id;
        this.sku = sku;
        this.number = number;
        this.manufacturedOn = manufacturedOn;
        this.expiresOn = expiresOn;
        this.status = status;
        this.restrictionReason = restrictionReason;
    }

    public static Batch create(Sku sku, BatchNumber number, LocalDate manufacturedOn, LocalDate expiresOn) {
        return new Batch(null, sku, number, manufacturedOn, expiresOn, BatchStatus.UNRESTRICTED, null);
    }

    public static Batch rehydrate(Long id, Sku sku, BatchNumber number, LocalDate manufacturedOn,
                                  LocalDate expiresOn, BatchStatus status, ReasonCode restrictionReason) {
        return new Batch(id, sku, number, manufacturedOn, expiresOn, status, restrictionReason);
    }

    // ---- queries --------------------------------------------------------

    /** The expiry date is the last usable day, so a batch expires the day after it. */
    public boolean isExpired(LocalDate today) { return today.isAfter(expiresOn); }

    /** True iff this batch may be picked today: in date <b>and</b> unrestricted. */
    public boolean isUsable(LocalDate today) { return status.usable() && !isExpired(today); }

    // ---- transitions ----------------------------------------------------

    /** Take the batch out of use pending inspection — the cold-chain excursion path. */
    public void quarantine(ReasonCode reason) {
        requireReason(reason);
        requireStatus("quarantined", BatchStatus.UNRESTRICTED);
        this.status = BatchStatus.QUARANTINED;
        this.restrictionReason = reason;
    }

    /** Inspection passed: return the batch to use. */
    public void release() {
        requireStatus("released", BatchStatus.QUARANTINED);
        this.status = BatchStatus.UNRESTRICTED;
        this.restrictionReason = null;
    }

    /** Inspection failed, or a recall: the batch is not coming back. */
    public void block(ReasonCode reason) {
        requireReason(reason);
        requireStatus("blocked", BatchStatus.UNRESTRICTED, BatchStatus.QUARANTINED);
        this.status = BatchStatus.BLOCKED;
        this.restrictionReason = reason;
    }

    /** Write the batch off entirely — expired or disposed. */
    public void scrap(ReasonCode reason) {
        requireReason(reason);
        requireStatus("scrapped", BatchStatus.UNRESTRICTED, BatchStatus.QUARANTINED, BatchStatus.BLOCKED);
        this.status = BatchStatus.SCRAPPED;
        this.restrictionReason = reason;
    }

    private void requireReason(ReasonCode reason) {
        if (reason == null) throw new IllegalArgumentException("a batch restriction requires a reason code");
    }

    private void requireStatus(String attempted, BatchStatus... legal) {
        for (BatchStatus s : legal) if (status == s) return;
        throw new IllegalBatchState(number, status, attempted);
    }

    public void assignId(Long id) { this.id = id; }

    // ---- accessors ------------------------------------------------------

    public Long id() { return id; }
    public Sku sku() { return sku; }
    public BatchNumber number() { return number; }
    public LocalDate manufacturedOn() { return manufacturedOn; }
    public LocalDate expiresOn() { return expiresOn; }
    public BatchStatus status() { return status; }
    public Optional<ReasonCode> restrictionReason() { return Optional.ofNullable(restrictionReason); }

    @Override public String toString() { return sku + "/" + number + " exp " + expiresOn + " [" + status + "]"; }
}
