package com.erp.llmgateway.infrastructure.rag;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.port.RagPort;
import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.Map;

/**
 * Adapter implementing {@link RagPort} over a sync HTTP call to the RAG service,
 * guarded by the Resilience4j "rag" circuit breaker. On an open breaker or a RAG
 * error the fallback returns a degraded result — the port never throws, so the
 * failure-mode policy (not an exception) decides what the caller sees.
 *
 * <p>Both outcomes are counted, because that policy decides which indicator
 * family can see an otherwise identical fault. Under {@code fail_open} the
 * request succeeds without the model: latency improves, the error rate stays
 * flat, and only {@code erp_llm_gateway_fallback_total} records that the answer
 * was degraded. The {@code ai-path-fallback-rate} indicator is the ratio of the
 * two counters, and it is the reason F7 is in the fault taxonomy.
 */
@Component
public class RagCircuitBreakerAdapter implements RagPort {

    private final RestClient rag;
    private final Counter requests;
    private final Counter fallbacks;

    public RagCircuitBreakerAdapter(@Qualifier("ragClient") RestClient ragClient, MeterRegistry registry) {
        this.rag = ragClient;
        this.requests = Counter.builder("erp_llm_gateway_requests")
                .description("Requests entering the AI path through the gateway.")
                .register(registry);
        this.fallbacks = Counter.builder("erp_llm_gateway_fallback")
                .description("AI-path requests served without the model because the breaker opened.")
                .register(registry);
    }

    @Override
    @CircuitBreaker(name = "rag", fallbackMethod = "fallback")
    public AssistResult query(AssistRequest request) {
        requests.increment();
        Map<?, ?> resp = rag.post().uri("/query").body(request.payload()).retrieve().body(Map.class);
        return AssistResult.fromRag(resp == null ? Map.of("degraded", true) : resp);
    }

    @SuppressWarnings("unused")
    private AssistResult fallback(AssistRequest request, Throwable t) {
        fallbacks.increment();
        return AssistResult.degraded(t.getClass().getSimpleName());
    }
}
