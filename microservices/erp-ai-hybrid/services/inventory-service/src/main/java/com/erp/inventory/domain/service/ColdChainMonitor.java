package com.erp.inventory.domain.service;

import com.erp.inventory.domain.model.ColdChainPolicy;
import com.erp.inventory.domain.model.DegreeMinutes;
import com.erp.inventory.domain.model.ExposureAssessment;
import com.erp.inventory.domain.model.TemperatureReading;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.Instant;
import java.util.Comparator;
import java.util.List;

/**
 * Domain service: integrates a probe's history into cumulative exposure and judges
 * it against a {@link ColdChainPolicy}.
 *
 * <p>Stateless and framework-free — it takes the readings it is given rather than
 * fetching them, so the decision rule is unit-testable without a probe, a broker or
 * a database, and the same rule serves the simulator and the physical rig.
 *
 * <p><b>Method.</b> Exposure is the integral of temperature above the limit over
 * time, by the trapezoid rule between consecutive readings, expressed in
 * degree-minutes. Readings outside the rolling window are dropped whole rather than
 * clipped at the boundary: at realistic sampling intervals the difference is far
 * below sensor noise, and clipping would make the figure depend on sample phase.
 */
public class ColdChainMonitor {

    private static final BigDecimal MILLIS_PER_MINUTE = BigDecimal.valueOf(60_000);
    private static final BigDecimal TWO = BigDecimal.valueOf(2);
    private static final int INTERNAL_SCALE = 6;

    private final ColdChainPolicy policy;

    public ColdChainMonitor(ColdChainPolicy policy) {
        if (policy == null) throw new IllegalArgumentException("policy required");
        this.policy = policy;
    }

    public ColdChainPolicy policy() { return policy; }

    /** Assess {@code readings} as of {@code now}, over the policy's rolling window. */
    public ExposureAssessment assess(List<TemperatureReading> readings, Instant now) {
        if (readings == null) throw new IllegalArgumentException("readings required");
        if (now == null) throw new IllegalArgumentException("assessment time required");

        List<TemperatureReading> inWindow = inWindow(readings, now);
        BigDecimal total = BigDecimal.ZERO;
        for (int i = 1; i < inWindow.size(); i++) {
            total = total.add(segmentExposure(inWindow.get(i - 1), inWindow.get(i)));
        }
        DegreeMinutes accumulated = new DegreeMinutes(total.setScale(DegreeMinutes.SCALE, RoundingMode.HALF_UP));
        return new ExposureAssessment(accumulated, policy.budget(), now);
    }

    private List<TemperatureReading> inWindow(List<TemperatureReading> readings, Instant now) {
        Instant from = now.minus(policy.window());
        return readings.stream()
                .filter(r -> !r.at().isBefore(from) && !r.at().isAfter(now))
                .sorted(Comparator.comparing(TemperatureReading::at))
                .toList();
    }

    /** Trapezoid area between two samples: mean excess above the limit × elapsed minutes. */
    private BigDecimal segmentExposure(TemperatureReading start, TemperatureReading end) {
        BigDecimal meanExcess = start.temperature().excessAbove(policy.upperLimit())
                .add(end.temperature().excessAbove(policy.upperLimit()))
                .divide(TWO, INTERNAL_SCALE, RoundingMode.HALF_UP);
        return meanExcess.multiply(minutesBetween(start.at(), end.at()));
    }

    private static BigDecimal minutesBetween(Instant from, Instant to) {
        return BigDecimal.valueOf(Duration.between(from, to).toMillis())
                .divide(MILLIS_PER_MINUTE, INTERNAL_SCALE, RoundingMode.HALF_UP);
    }
}
