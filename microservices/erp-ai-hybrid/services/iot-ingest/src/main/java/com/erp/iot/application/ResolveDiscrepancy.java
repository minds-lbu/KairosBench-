package com.erp.iot.application;

import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.OutagePolicy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;
import com.erp.iot.domain.model.ToleranceRule;
import com.erp.iot.domain.port.AiAdvisor;
import com.erp.iot.domain.port.ResolutionPublisher;
import com.erp.iot.domain.port.StockActuator;

import java.util.Optional;

/**
 * Stage 3 — decide what to do about an open discrepancy, then do it.
 *
 * This is where the experiment lives. The class under test is the *decision procedure*:
 * C0 resolves from the threshold rule, C1 asks the AI layer through llm-gateway, and
 * when the AI cannot answer the {@link OutagePolicy} decides whether an unguided write
 * still happens. Every outcome is published to actuation.results with its provenance,
 * so the oracle can score it and the two classes stay comparable.
 */
public class ResolveDiscrepancy {

    private final ToleranceRule rule;
    private final AiAdvisor advisor;
    private final StockActuator actuator;
    private final ResolutionPublisher results;
    private final RequestClass requestClass;
    private final OutagePolicy outagePolicy;

    public ResolveDiscrepancy(ToleranceRule rule, AiAdvisor advisor, StockActuator actuator,
                              ResolutionPublisher results, RequestClass requestClass,
                              OutagePolicy outagePolicy) {
        this.rule = rule;
        this.advisor = advisor;
        this.actuator = actuator;
        this.results = results;
        this.requestClass = requestClass;
        this.outagePolicy = outagePolicy;
    }

    public Resolution resolve(Discrepancy discrepancy) {
        Resolution resolution = decide(discrepancy);
        if (resolution.actuates()) actuate(discrepancy, resolution);
        results.publish(discrepancy, resolution, requestClass);
        return resolution;
    }

    /**
     * The two acting outcomes reach different ERP operations — correct the book, or raise
     * a recount and leave it alone. Both are available to C0 and C1 alike; which one gets
     * chosen is the decision under test, and the dispatch below must never depend on the
     * request class or the comparison stops being paired.
     */
    private void actuate(Discrepancy discrepancy, Resolution resolution) {
        int observed = discrepancy.divergence().correctedUnits();
        switch (resolution.action()) {
            case ADJUST -> actuator.correct(discrepancy.sku(), discrepancy.deviceId(), observed,
                    resolution.rationale(), discrepancy.id());
            case FLAG_FOR_COUNT -> actuator.openCount(discrepancy.sku(), discrepancy.deviceId(), observed,
                    resolution.rationale(), discrepancy.id());
            case IGNORE -> { /* not an acting outcome; actuates() already excluded it */ }
        }
    }

    private Resolution decide(Discrepancy discrepancy) {
        if (!requestClass.usesAi()) {
            return rule.resolve(discrepancy.divergence());   // Class C0 — the control
        }

        Optional<Resolution> advice = advisor.advise(discrepancy);
        if (advice.isPresent()) {
            return advice.get();                            // Class C1 — the AI decision
        }

        // The AI layer produced nothing usable. On a read path this would be a degraded
        // answer string; on a write path it is the difference between a possibly-wrong
        // mutation and a divergence left to grow.
        return outagePolicy.writesOnOutage()
                ? rule.resolve(discrepancy.divergence()).asDegraded()
                : Resolution.none(outagePolicy.outageReason());
    }
}
