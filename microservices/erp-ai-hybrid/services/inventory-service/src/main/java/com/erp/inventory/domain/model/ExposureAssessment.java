package com.erp.inventory.domain.model;

import java.time.Instant;

/** The outcome of assessing a batch's temperature history against its policy. */
public record ExposureAssessment(DegreeMinutes accumulated, DegreeMinutes budget, Instant assessedAt) {

    public ExposureAssessment {
        if (accumulated == null) throw new IllegalArgumentException("accumulated exposure required");
        if (budget == null) throw new IllegalArgumentException("budget required");
        if (assessedAt == null) throw new IllegalArgumentException("assessment time required");
    }

    /** At the budget is still within it — only exceeding it breaches. */
    public boolean withinBudget() { return !accumulated.exceeds(budget); }

    public boolean breached() { return !withinBudget(); }

    /** What is left of the budget; zero once breached. */
    public DegreeMinutes headroom() { return budget.minusFlooring(accumulated); }
}
