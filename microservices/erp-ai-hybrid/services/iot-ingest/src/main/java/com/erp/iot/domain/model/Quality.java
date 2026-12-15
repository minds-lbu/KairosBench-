package com.erp.iot.domain.model;

/**
 * Self-reported reading quality (device-protocol §1). A node that has lost its tare
 * reports UNCALIBRATED rather than silently lying, so the decision path can refuse to
 * act on it — a wrong reading acted upon is worse than no reading.
 */
public enum Quality {
    OK, STALE, UNCALIBRATED, FAULT;

    public static Quality from(String value) {
        if (value == null) return OK;
        try {
            return valueOf(value.trim().toUpperCase());
        } catch (IllegalArgumentException e) {
            return FAULT;
        }
    }

    /** Only OK readings may drive an ERP write. */
    public boolean trustworthy() { return this == OK; }
}
