package com.erp.iot.domain.port;

import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Resolution;

import java.util.Optional;

/**
 * Outbound port to the AI layer, through llm-gateway and nowhere else (invariant #2).
 *
 * Never throws. An empty result means "the AI layer produced no usable decision" —
 * unreachable, breaker open, degraded, or an answer with no recognisable action in it.
 * The {@link com.erp.iot.domain.model.OutagePolicy} then decides what happens, exactly
 * as llm-gateway's RagPort leaves the failure-mode policy in charge.
 */
public interface AiAdvisor {
    Optional<Resolution> advise(Discrepancy discrepancy);
}
