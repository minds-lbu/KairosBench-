package com.erp.inventory.domain.model;

/**
 * The posting indicator on a document line (SAP SHKZG). Quantities on lines are
 * always positive; the indicator carries the direction, which is what makes a
 * transfer expressible as one balanced document rather than two signed writes.
 */
public enum DebitCredit {

    DEBIT,      // into the segment
    CREDIT;     // out of the segment

    public DebitCredit flip() { return this == DEBIT ? CREDIT : DEBIT; }
}
