package com.erp.iot.domain.model;

/**
 * A decision about a discrepancy, plus its provenance.
 *
 * {@code source} is what makes the C0/C1 comparison auditable after the fact: every
 * row on actuation.results says whether a rule or the AI produced it, and whether the
 * AI was degraded at the time.
 */
public record Resolution(Action action, String rationale, Source source, boolean degraded) {

    public enum Source {
        /** The deterministic threshold rule (Class C0, or the C1 fallback under fail_open). */
        RULE,
        /** A RAG decision through llm-gateway (Class C1). */
        AI,
        /** Nothing decided — fail_closed or shed. The discrepancy stays open. */
        NONE
    }

    public Resolution {
        if (action == null) throw new IllegalArgumentException("action required");
        source = source == null ? Source.NONE : source;
        rationale = rationale == null ? "" : rationale;
    }

    public static Resolution rule(Action action, String rationale) {
        return new Resolution(action, rationale, Source.RULE, false);
    }

    public static Resolution ai(Action action, String rationale) {
        return new Resolution(action, rationale, Source.AI, false);
    }

    /** Nothing was decided; no ERP write happens and the discrepancy remains open. */
    public static Resolution none(String reason) {
        return new Resolution(Action.IGNORE, reason, Source.NONE, true);
    }

    /** Mark a decision as taken while the AI layer was unavailable (fail_open). */
    public Resolution asDegraded() {
        return new Resolution(action, rationale, source, true);
    }

    /** True iff this resolution should actually touch ERP state. */
    public boolean actuates() { return source != Source.NONE && action.writesStock(); }
}
