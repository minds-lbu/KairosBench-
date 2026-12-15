package com.erp.inventory.application;

/**
 * How much of the ERP domain the running service uses.
 *
 * <p>An <b>experimental factor</b>, not a migration flag. The two levels do the same
 * business thing at different depths of realism, and the difference between them —
 * what plant/bin/batch resolution and posted documents cost a microservices baseline —
 * is a number worth reporting rather than absorbing silently.
 *
 * <p>{@code THIN} stays the default until B1/B2/B4 have been re-baselined under
 * {@code FULL} and both sets recorded. See docs/design/README.md §5.
 */
public enum ErpDepth {

    /** One stock row per sku. Preserves every measurement taken before Phase 5. */
    THIN,

    /**
     * Stock resolved to plant → storage location → bin → batch → condition, with every
     * change carried by a posted material document.
     */
    FULL;

    public boolean isFull() { return this == FULL; }

    public static ErpDepth from(String value) {
        if (value == null || value.isBlank()) return THIN;
        return valueOf(value.trim().toUpperCase());
    }
}
