package com.erp.llmgateway.infrastructure.perception;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.port.PerceptionPort;
import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.Map;

/**
 * {@link PerceptionPort} over HTTP to perception-service, guarded by its OWN breaker
 * ("perception"), separate from "rag": the two tiers fail independently, and in C3 a
 * tripped LLM breaker must not take the small model down with it.
 */
@Component
public class PerceptionCircuitBreakerAdapter implements PerceptionPort {

    private final RestClient perception;
    private final Counter requests;
    private final Counter fallbacks;

    public PerceptionCircuitBreakerAdapter(@Qualifier("perceptionClient") RestClient perceptionClient,
                                           MeterRegistry registry) {
        this.perception = perceptionClient;
        this.requests = Counter.builder("erp_llm_gateway_perception_requests")
                .description("Requests routed to the small multimodal model (C2, C3 first stage).")
                .register(registry);
        this.fallbacks = Counter.builder("erp_llm_gateway_perception_fallback")
                .description("Perception requests served degraded because its breaker opened.")
                .register(registry);
    }

    @Override
    @CircuitBreaker(name = "perception", fallbackMethod = "fallback")
    public AssistResult decide(AssistRequest request) {
        requests.increment();
        Map<?, ?> resp = perception.post().uri("/v1/decide").body(request.payload()).retrieve().body(Map.class);
        return AssistResult.fromRag(resp == null ? Map.of("degraded", true) : resp);
    }

    @SuppressWarnings("unused")
    private AssistResult fallback(AssistRequest request, Throwable t) {
        fallbacks.increment();
        return AssistResult.degraded(t.getClass().getSimpleName());
    }
}
