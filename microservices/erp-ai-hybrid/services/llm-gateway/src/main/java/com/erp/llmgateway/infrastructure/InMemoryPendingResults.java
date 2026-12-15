package com.erp.llmgateway.infrastructure;

import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.port.PendingResults;
import org.springframework.stereotype.Component;

import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/** In-memory {@link PendingResults} store (single-instance async result cache). */
@Component
public class InMemoryPendingResults implements PendingResults {

    private final ConcurrentHashMap<String, AssistResult> results = new ConcurrentHashMap<>();

    @Override public void complete(String requestId, AssistResult result) { results.put(requestId, result); }

    @Override public Optional<AssistResult> find(String requestId) {
        return Optional.ofNullable(results.get(requestId));
    }
}
