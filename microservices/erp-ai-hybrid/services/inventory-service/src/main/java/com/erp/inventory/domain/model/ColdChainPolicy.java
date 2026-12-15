package com.erp.inventory.domain.model;

import java.time.Duration;

/**
 * The cold-chain rule a batch is held to: how much cumulative exposure above
 * {@code upperLimit} is tolerated inside a rolling {@code window}.
 *
 * <p>This is what makes the cold-chain decision a different <em>shape</em> from the
 * shelf-divergence decision — a budget over time rather than a threshold on one
 * number — which is how the study shows its finding generalises across decision
 * types instead of being an artefact of one.
 */
public record ColdChainPolicy(Celsius upperLimit, DegreeMinutes budget, Duration window) {
    public ColdChainPolicy {
        if (upperLimit == null) throw new IllegalArgumentException("upper limit required");
        if (budget == null) throw new IllegalArgumentException("budget required");
        if (window == null || window.isZero() || window.isNegative())
            throw new IllegalArgumentException("window must be positive: " + window);
    }
}
