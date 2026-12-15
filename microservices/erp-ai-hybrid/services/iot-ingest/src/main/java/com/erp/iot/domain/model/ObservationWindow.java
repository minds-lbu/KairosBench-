package com.erp.iot.domain.model;

import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;

/**
 * The temporal context for one SKU: a bounded ring of recent observed unit counts, plus
 * how long the current divergence episode has been continuously open.
 *
 * This is the entire structural difference between C0 and C1. C0 resolves from a single
 * instantaneous number and therefore cannot separate a pick awaiting its gate scan from
 * real shrinkage — they have identical magnitudes. Both cases are distinguishable only
 * over time: a pick clears within the scan window, shrinkage persists. C1 receives this
 * window and the retrieved policy that names the window length; C0 receives neither.
 *
 * Mutable and not thread-safe on its own; guarded by the per-SKU map in DetectDiscrepancy.
 */
public class ObservationWindow {

    private final int size;
    private final Deque<Double> recent = new ArrayDeque<>();
    private Instant openSince;

    public ObservationWindow(int size) {
        if (size < 1) throw new IllegalArgumentException("window size must be at least 1");
        this.size = size;
    }

    public void observe(double units) {
        recent.addLast(units);
        while (recent.size() > size) {
            recent.removeFirst();
        }
    }

    public List<Double> recent() { return List.copyOf(recent); }

    /** Start (or continue) a divergence episode. Idempotent — the clock is not restarted. */
    public void markOpen(Instant now) {
        if (openSince == null) openSince = now;
    }

    /** The divergence fell back inside the detection floor; the episode is over. */
    public void markClear() { openSince = null; }

    public boolean isOpen() { return openSince != null; }

    /** How long the current episode has been open. Zero when nothing is open. */
    public long persistedMillis(Instant now) {
        return openSince == null ? 0L : Math.max(0L, now.toEpochMilli() - openSince.toEpochMilli());
    }
}
