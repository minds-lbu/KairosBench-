package com.erp.iot.domain.model;

/**
 * The three resolutions available to both C0 and C1. Kept identical across the two
 * classes on purpose: the paired comparison requires the same achievable outcome set,
 * so any accuracy difference is attributable to the decision procedure alone.
 */
public enum Action {
    /** Correct the book figure to the observed count. */
    ADJUST,
    /** Too large to correct silently — raise a physical recount. */
    FLAG_FOR_COUNT,
    /** The divergence is noise, drift, or a pick in flight; do nothing. */
    IGNORE;

    public static Action from(String value) {
        if (value == null) return IGNORE;
        try {
            return valueOf(value.trim().toUpperCase());
        } catch (IllegalArgumentException e) {
            return IGNORE;
        }
    }

    /** ADJUST and FLAG_FOR_COUNT both reconcile the book figure; IGNORE does not. */
    public boolean writesStock() { return this == ADJUST || this == FLAG_FOR_COUNT; }
}
