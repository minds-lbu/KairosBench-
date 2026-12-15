package com.erp.inventory.domain.model;

import java.time.Instant;
import java.util.Optional;

/**
 * PhysicalInventoryDocument aggregate root — a recount raised against one stock segment.
 *
 * <p>This is what {@code FLAG_FOR_COUNT} actually produces. Rather than adjusting the
 * book to an observation nobody has verified, the book figure is frozen, a human (or a
 * second modality) counts, and the difference posts as a coded 701 surplus or 702 loss.
 *
 * <p>Freezing the book quantity at open time matters: the variance must be measured
 * against what the system believed when the divergence was raised, not against whatever
 * the stock has done since.
 */
public class PhysicalInventoryDocument {

    private Long id;                            // null until persisted
    private final DocumentNumber number;
    private final StockSegmentKey segment;
    private final Quantity bookQuantity;
    private final ReasonCode reason;
    private final SourceClass sourceClass;
    private final String decisionId;            // nullable — the AI decision that raised it
    private final String openedBy;
    private final Instant openedAt;

    private PhysicalInventoryStatus status;
    private Quantity countedQuantity;           // null until counted
    private String countedBy;
    private Instant countedAt;
    private DocumentNumber differenceDocument;  // null until posted

    private PhysicalInventoryDocument(Long id, DocumentNumber number, StockSegmentKey segment,
                                      Quantity bookQuantity, ReasonCode reason, SourceClass sourceClass,
                                      String decisionId, String openedBy, Instant openedAt,
                                      PhysicalInventoryStatus status, Quantity countedQuantity,
                                      String countedBy, Instant countedAt, DocumentNumber differenceDocument) {
        if (number == null) throw new IllegalArgumentException("document number required");
        if (segment == null) throw new IllegalArgumentException("segment required");
        if (bookQuantity == null) throw new IllegalArgumentException("book quantity required");
        if (reason == null) throw new IllegalArgumentException("reason code required");
        if (sourceClass == null) throw new IllegalArgumentException("source class required");
        if (openedBy == null || openedBy.isBlank()) throw new IllegalArgumentException("openedBy required");
        if (openedAt == null) throw new IllegalArgumentException("opening timestamp required");
        this.id = id;
        this.number = number;
        this.segment = segment;
        this.bookQuantity = bookQuantity;
        this.reason = reason;
        this.sourceClass = sourceClass;
        this.decisionId = decisionId;
        this.openedBy = openedBy;
        this.openedAt = openedAt;
        this.status = status;
        this.countedQuantity = countedQuantity;
        this.countedBy = countedBy;
        this.countedAt = countedAt;
        this.differenceDocument = differenceDocument;
    }

    public static PhysicalInventoryDocument open(DocumentNumber number, StockSegmentKey segment,
                                                 Quantity bookQuantity, ReasonCode reason,
                                                 SourceClass sourceClass, String decisionId,
                                                 String openedBy, Instant openedAt) {
        return new PhysicalInventoryDocument(null, number, segment, bookQuantity, reason, sourceClass,
                decisionId, openedBy, openedAt, PhysicalInventoryStatus.OPEN, null, null, null, null);
    }

    public static PhysicalInventoryDocument rehydrate(Long id, DocumentNumber number, StockSegmentKey segment,
                                                      Quantity bookQuantity, ReasonCode reason,
                                                      SourceClass sourceClass, String decisionId,
                                                      String openedBy, Instant openedAt,
                                                      PhysicalInventoryStatus status, Quantity countedQuantity,
                                                      String countedBy, Instant countedAt,
                                                      DocumentNumber differenceDocument) {
        return new PhysicalInventoryDocument(id, number, segment, bookQuantity, reason, sourceClass, decisionId,
                openedBy, openedAt, status, countedQuantity, countedBy, countedAt, differenceDocument);
    }

    // ---- transitions ----------------------------------------------------

    public void recordCount(Quantity counted, String by, Instant at) {
        requireStatus("counted", PhysicalInventoryStatus.OPEN);
        if (counted == null) throw new IllegalArgumentException("counted quantity required");
        if (!counted.uom().equals(bookQuantity.uom()))
            throw new IllegalArgumentException("count must be in " + bookQuantity.uom() + ", got " + counted.uom());
        this.countedQuantity = counted;
        this.countedBy = by;
        this.countedAt = at;
        this.status = PhysicalInventoryStatus.COUNTED;
    }

    public void markPosted(DocumentNumber materialDocument) {
        requireStatus("posted", PhysicalInventoryStatus.COUNTED);
        this.differenceDocument = materialDocument;
        this.status = PhysicalInventoryStatus.POSTED;
    }

    /**
     * Counted minus book, as the net effect on the segment — so the posting use case
     * can hand it straight to a surplus or loss document.
     */
    public SegmentDelta variance() {
        if (countedQuantity == null)
            throw new IllegalCountState(number, status, "measured for variance");
        return new SegmentDelta(segment,
                countedQuantity.amount().subtract(bookQuantity.amount()), bookQuantity.uom());
    }

    public boolean hasVariance() { return variance().amount().signum() != 0; }

    private void requireStatus(String attempted, PhysicalInventoryStatus... legal) {
        for (PhysicalInventoryStatus s : legal) if (status == s) return;
        throw new IllegalCountState(number, status, attempted);
    }

    public void assignId(Long id) { this.id = id; }

    // ---- accessors ------------------------------------------------------

    public Long id() { return id; }
    public DocumentNumber number() { return number; }
    public StockSegmentKey segment() { return segment; }
    public Quantity bookQuantity() { return bookQuantity; }
    public ReasonCode reason() { return reason; }
    public SourceClass sourceClass() { return sourceClass; }
    public Optional<String> decisionId() { return Optional.ofNullable(decisionId); }
    public String openedBy() { return openedBy; }
    public Instant openedAt() { return openedAt; }
    public PhysicalInventoryStatus status() { return status; }
    public Optional<Quantity> countedQuantity() { return Optional.ofNullable(countedQuantity); }
    public Optional<String> countedBy() { return Optional.ofNullable(countedBy); }
    public Optional<Instant> countedAt() { return Optional.ofNullable(countedAt); }
    public Optional<DocumentNumber> differenceDocument() { return Optional.ofNullable(differenceDocument); }

    @Override public String toString() {
        return "PhysicalInventory[" + number + " " + segment + " book=" + bookQuantity + " " + status + "]";
    }
}
