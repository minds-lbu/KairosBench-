package com.erp.iot.domain.model;

/**
 * Class C0 — the deterministic threshold policy, and the control for C1.
 *
 * It sees exactly one number: the instantaneous divergence. That is its defining
 * limitation and the point of including it. A pick in flight and real shrinkage produce
 * the same magnitude, so no choice of threshold classifies both correctly; the rule's
 * accuracy ceiling is set by the physics, not by tuning. C1 gets the same input plus
 * temporal context, which is the only thing that separates those two cases.
 *
 * This is the actuation-path twin of the A/A′ pairing: same input, same available
 * outcomes, one path with AI.
 */
public record ToleranceRule(double toleranceUnits, double countThresholdUnits) {

    public ToleranceRule {
        if (toleranceUnits < 0) throw new IllegalArgumentException("toleranceUnits must not be negative");
        if (countThresholdUnits <= toleranceUnits) {
            throw new IllegalArgumentException("countThresholdUnits must exceed toleranceUnits");
        }
    }

    public Resolution resolve(Divergence divergence) {
        double magnitude = divergence.magnitudeUnits();
        if (divergence.withinTolerance(toleranceUnits)) {
            return Resolution.rule(Action.IGNORE,
                    "divergence %.2f units within tolerance %.2f".formatted(magnitude, toleranceUnits));
        }
        if (magnitude >= countThresholdUnits) {
            return Resolution.rule(Action.FLAG_FOR_COUNT,
                    "divergence %.2f units at or beyond recount threshold %.2f"
                            .formatted(magnitude, countThresholdUnits));
        }
        return Resolution.rule(Action.ADJUST,
                "divergence %.2f units exceeds tolerance %.2f".formatted(magnitude, toleranceUnits));
    }
}
