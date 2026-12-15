package com.erp.llmgateway.application;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.model.FailureMode;
import com.erp.llmgateway.domain.port.AssistQueue;
import com.erp.llmgateway.domain.port.PendingResults;
import org.junit.jupiter.api.Test;

import java.util.*;

import static org.assertj.core.api.Assertions.assertThat;

/** Outside-in test of the sync + async assist orchestration against port fakes. */
class AssistServiceTest {

    private final AssistRequest req = AssistRequest.of(Map.of("query", "return policy?"));

    private AssistService service(AssistResult ragResult, FailureMode mode, FakeQueue q, FakePending p) {
        return new AssistService(r -> ragResult, q, p, mode);
    }

    @Test
    void syncHealthyResultDoesNotPropagate() {
        var outcome = service(new AssistResult(false, Map.of("answer", "hi")),
                FailureMode.FAIL_CLOSED, new FakeQueue(), new FakePending()).assist(req);
        assertThat(outcome.propagateFailure()).isFalse();
        assertThat(outcome.result().asResponse()).containsEntry("answer", "hi");
    }

    @Test
    void syncDegradedFailClosedPropagates() {
        var outcome = service(AssistResult.degraded("open"), FailureMode.FAIL_CLOSED,
                new FakeQueue(), new FakePending()).assist(req);
        assertThat(outcome.propagateFailure()).isTrue();
    }

    @Test
    void syncDegradedFailOpenDoesNotPropagate() {
        var outcome = service(AssistResult.degraded("open"), FailureMode.FAIL_OPEN,
                new FakeQueue(), new FakePending()).assist(req);
        assertThat(outcome.propagateFailure()).isFalse();
        assertThat(outcome.result().asResponse()).containsEntry("degraded", true);
    }

    @Test
    void submitDispatchesWithCorrelationId() {
        FakeQueue q = new FakeQueue();
        String id = service(null, FailureMode.FAIL_OPEN, q, new FakePending()).submit(req);
        assertThat(id).isNotBlank();
        assertThat(q.submitted).containsKey(id);
        assertThat(q.submitted.get(id).withRequestId(id)).containsEntry("requestId", id);
    }

    @Test
    void completeThenPollReturnsResult() {
        FakePending p = new FakePending();
        AssistService svc = service(null, FailureMode.FAIL_OPEN, new FakeQueue(), p);
        svc.complete("abc", new AssistResult(false, Map.of("answer", "done")));
        assertThat(svc.poll("abc")).isPresent();
        assertThat(svc.poll("missing")).isEmpty();
    }

    static class FakeQueue implements AssistQueue {
        final Map<String, AssistRequest> submitted = new LinkedHashMap<>();
        public void submit(String requestId, AssistRequest request) { submitted.put(requestId, request); }
    }

    static class FakePending implements PendingResults {
        final Map<String, AssistResult> store = new HashMap<>();
        public void complete(String id, AssistResult r) { store.put(id, r); }
        public Optional<AssistResult> find(String id) { return Optional.ofNullable(store.get(id)); }
    }
}
