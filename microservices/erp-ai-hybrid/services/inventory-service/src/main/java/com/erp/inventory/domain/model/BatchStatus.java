package com.erp.inventory.domain.model;

/**
 * The quality judgement standing over a whole batch.
 *
 * <pre>
 *   UNRESTRICTED ──quarantine──▶ QUARANTINED ──release──▶ UNRESTRICTED
 *        │                            │
 *        ├──────── block ─────────────┤
 *        ▼                            ▼
 *      BLOCKED ◀─────────────────────-┘
 *        │
 *        └──── scrap ────▶ SCRAPPED   (terminal; reachable from any live state)
 * </pre>
 *
 * <p>Blocked is not releasable: unblocking a batch is a fresh quality decision, and
 * correcting a mistaken <em>posting</em> is a document reversal, not a status change.
 */
public enum BatchStatus {

    UNRESTRICTED(true),
    QUARANTINED(false),
    BLOCKED(false),
    SCRAPPED(false);

    private final boolean usable;

    BatchStatus(boolean usable) { this.usable = usable; }

    /** True iff a batch in this status may be picked. Expiry is checked separately. */
    public boolean usable() { return usable; }
}
