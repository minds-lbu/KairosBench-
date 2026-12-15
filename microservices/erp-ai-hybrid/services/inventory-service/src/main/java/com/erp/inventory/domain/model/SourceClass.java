package com.erp.inventory.domain.model;

/**
 * Which request class caused a posting. This column is the reason "how much of
 * this warehouse's stock was moved by an AI decision, and how often was it
 * wrong?" is a SQL query rather than a trace-mining exercise.
 */
public enum SourceClass {

    MANUAL,     // an operator, via the API
    A,          // the order saga (Class A) — reservations, shipment
    C0,         // IoT actuation resolved by the deterministic tolerance rule
    C1,         // IoT actuation resolved by a RAG decision
    // Appended, never reordered: STRING-mapped, and a fresh schema's CHECK constraint is
    // built from this list. An EXISTING volume keeps the old constraint (ddl-auto=update
    // does not alter it) — recreate it before a C2/C3 run under IOT_ACTUATION_MODE=document.
    C2,         // IoT actuation resolved by the small multimodal model (perception-service)
    C3,         // C2, escalated to a RAG decision when unsure or when its sensors disagree
    D0,         // an approved rule-based recommendation
    D1          // an approved RAG recommendation
}
