package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.Batches;
import com.erp.inventory.domain.port.StockSegments;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;

/**
 * Resolves a reservation down to the bins and batches it will actually be picked from.
 *
 * <p>FEFO is applied at <b>segment</b> granularity, not batch granularity, because one
 * batch can sit in several bins and a reservation has to name the bin. The policy itself
 * is not duplicated — usability comes from {@link Batch#isUsable} and ordering from
 * {@link Batch#BY_EXPIRY_THEN_NUMBER}, the same rules {@code FefoAllocator} applies.
 *
 * <p>Draw order: usable batched segments in FEFO order, then unbatched segments by bin
 * code. Perishable stock goes first, and the bin tie-break keeps allocation reproducible
 * across runs of the same benchmark.
 */
public class ReserveFromSegments {

    private final StockSegments segments;
    private final Batches batches;

    public ReserveFromSegments(StockSegments segments, Batches batches) {
        this.segments = segments;
        this.batches = batches;
    }

    /**
     * Allocate {@code required} across the material's segments in this plant and hold it.
     * All-or-nothing: a shortfall holds nothing, so a failed reservation leaves no stock
     * stranded behind a half-applied allocation.
     */
    public List<SegmentHold> allocate(Sku sku, Plant plant, Quantity required, LocalDate today) {
        if (required == null || !required.isPositive())
            throw new IllegalArgumentException("required quantity must be > 0");

        List<StockSegment> candidates = drawOrder(sku, plant, today, required.uom());

        // Phase 1 — plan the draw without touching anything.
        List<SegmentHold> planned = new ArrayList<>();
        Quantity outstanding = required;
        for (StockSegment segment : candidates) {
            if (outstanding.isZero()) break;
            Quantity drawn = segment.available().isLessThan(outstanding) ? segment.available() : outstanding;
            if (!drawn.isPositive()) continue;
            planned.add(new SegmentHold(segment.key(), drawn));
            outstanding = outstanding.minus(drawn);
        }
        if (!outstanding.isZero())
            throw new InsufficientStock(required.minus(outstanding), required);

        // Phase 2 — the whole allocation is known to fit, so apply it.
        return apply(planned, (segment, hold) -> segment.hold(hold.quantity()));
    }

    /** Return every held unit to availability (cancellation or TTL expiry). */
    public void release(List<SegmentHold> holds) {
        apply(holds, (segment, hold) -> segment.releaseHold(hold.quantity()));
    }

    /** Finalise the holds. On-hand leaves separately, through a posted goods issue. */
    public void commit(List<SegmentHold> holds) {
        apply(holds, (segment, hold) -> segment.commitHold(hold.quantity()));
    }

    private interface Effect { void apply(StockSegment segment, SegmentHold hold); }

    private List<SegmentHold> apply(List<SegmentHold> holds, Effect effect) {
        for (SegmentHold hold : holds) {
            StockSegment segment = segments.findForUpdate(hold.segment())
                    .orElseThrow(() -> new StockSegmentNotFound(hold.segment()));
            effect.apply(segment, hold);
            segments.save(segment);
        }
        return List.copyOf(holds);
    }

    /**
     * Usable, available segments in the order they should be drawn from: batched first in
     * FEFO order, then unbatched by bin.
     */
    private List<StockSegment> drawOrder(Sku sku, Plant plant, LocalDate today, UnitOfMeasure uom) {
        record Candidate(StockSegment segment, Optional<Batch> batch) {}

        return segments.findBySkuAndPlant(sku, plant).stream()
                .filter(StockSegment::countsTowardsAvailability)
                .filter(s -> s.available().isPositive())
                .filter(s -> s.onHand().uom().equals(uom))
                .map(s -> new Candidate(s, s.key().batch().flatMap(batches::byNumber)))
                // a batched segment whose batch is unknown or unusable is not pickable
                .filter(c -> c.segment().key().batch().isEmpty()
                        || c.batch().filter(b -> b.isUsable(today)).isPresent())
                .sorted(Comparator
                        .comparingInt((Candidate c) -> c.batch().isPresent() ? 0 : 1)
                        .thenComparing(c -> c.batch().map(Batch::expiresOn).orElse(LocalDate.MAX))
                        .thenComparing(c -> c.batch().map(b -> b.number().value()).orElse(""))
                        .thenComparing(c -> c.segment().key().bin().code()))
                .map(Candidate::segment)
                .toList();
    }
}
