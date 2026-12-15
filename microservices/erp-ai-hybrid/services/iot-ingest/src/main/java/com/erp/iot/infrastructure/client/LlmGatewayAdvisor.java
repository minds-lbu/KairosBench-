package com.erp.iot.infrastructure.client;

import com.erp.iot.domain.model.Action;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;
import com.erp.iot.domain.port.AiAdvisor;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

/**
 * The AI decision path for Classes C1–C3, through llm-gateway and nowhere else:
 *
 *   C1 → llm-gateway → RAG over the inventory tolerance policy
 *   C2 → llm-gateway → perception-service (the small multimodal model)
 *   C3 → llm-gateway → perception-service, escalating to RAG when it is unsure
 *
 * The gateway routes on {@code request_class}; this adapter only labels the request.
 * Invariant #2 holds on the actuation path exactly as it does for Classes A′ and B:
 * iot-ingest has no rag-service or perception-service URL.
 *
 * Never throws. Empty means no usable decision (unreachable, breaker open, degraded
 * envelope, or an answer with no recognisable action), and the OutagePolicy takes over.
 */
@Component
public class LlmGatewayAdvisor implements AiAdvisor {

    private static final Logger log = LoggerFactory.getLogger(LlmGatewayAdvisor.class);

    private final RestClient llmGateway;
    private final RequestClass requestClass;

    public LlmGatewayAdvisor(RestClient llmGatewayClient, RequestClass requestClass) {
        this.llmGateway = llmGatewayClient;
        this.requestClass = requestClass;
    }

    /**
     * The decision request. C1's body is exactly what it always was — three fields —
     * because every collected C1 number was measured against it. C2/C3 add the structured
     * context the small model reads; the prompt is shared, so a C3 escalation asks the
     * LLM precisely the C1 question.
     */
    static Map<String, Object> requestBody(Discrepancy d, RequestClass requestClass) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("query", prompt(d));
        request.put("mode", "answer");
        request.put("request_class", requestClass.name());
        if (requestClass.sendsContext()) {
            Map<String, Object> ctx = new LinkedHashMap<>();
            ctx.put("sku", d.sku().value());
            ctx.put("device_id", d.deviceId() == null ? null : d.deviceId().value());
            ctx.put("believed_units", d.divergence().believedUnits());
            ctx.put("observed_units", d.divergence().observedUnits());
            ctx.put("delta_units", d.divergence().deltaUnits());
            ctx.put("recent_observations", d.recentObservations());
            ctx.put("persisted_ms", d.persistedMillis());
            ctx.put("seq", d.seq());
            request.put("context", ctx);
        }
        return request;
    }

    @Override
    public Optional<Resolution> advise(Discrepancy d) {
        try {
            Map<?, ?> response = llmGateway.post().uri("/v1/assist")
                    .body(requestBody(d, requestClass)).retrieve().body(Map.class);

            if (response == null || Boolean.TRUE.equals(response.get("degraded"))) {
                return Optional.empty();
            }
            Object raw = response.get("answer");
            String answer = raw == null ? "" : String.valueOf(raw);
            return firstAction(answer).map(action -> Resolution.ai(action, summarise(answer)));
        } catch (Exception e) {
            log.debug("AI advice unavailable for {}: {}", d.sku(), e.toString());
            return Optional.empty();
        }
    }

    /**
     * The temporal context is the whole point of the prompt: recent readings and how
     * long the divergence has been open are what let the model separate a pick awaiting
     * its gate scan from real shrinkage. The retrieved policy supplies the scan window.
     */
    private static String prompt(Discrepancy d) {
        return ("Inventory discrepancy on %s. The ERP records %d units on hand; "
                + "the shelf sensor reads %.2f units (delta %.2f). "
                + "Recent observed counts, oldest first: %s. "
                + "The divergence has been continuously open for %d ms. "
                + "Applying the inventory tolerance policy, reply with exactly one of "
                + "ADJUST, FLAG_FOR_COUNT or IGNORE, then one sentence of justification.")
                .formatted(d.sku().value(), d.divergence().believedUnits(),
                        d.divergence().observedUnits(), d.divergence().deltaUnits(),
                        d.recentObservations(), d.persistedMillis());
    }

    /**
     * Take the action token that appears EARLIEST in the answer. A model that writes
     * "IGNORE — this is a pick in flight, do not ADJUST" names two actions; first-mention
     * is the decision and the rest is justification. Checking in enum order instead would
     * silently invert that answer.
     */
    static Optional<Action> firstAction(String answer) {
        if (answer == null || answer.isBlank()) return Optional.empty();
        String upper = answer.toUpperCase();
        Action found = null;
        int best = Integer.MAX_VALUE;
        for (Action candidate : Action.values()) {
            int at = upper.indexOf(candidate.name());
            if (at >= 0 && at < best) {
                best = at;
                found = candidate;
            }
        }
        return Optional.ofNullable(found);
    }

    private static String summarise(String answer) {
        String clean = answer.replaceAll("\\s+", " ").trim();
        return clean.length() <= 240 ? clean : clean.substring(0, 240) + "…";
    }
}
