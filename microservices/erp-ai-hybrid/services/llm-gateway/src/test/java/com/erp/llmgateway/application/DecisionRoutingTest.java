package com.erp.llmgateway.application;

import com.erp.llmgateway.application.AssistServiceTest.FakePending;
import com.erp.llmgateway.application.AssistServiceTest.FakeQueue;
import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.model.DecisionRoute;
import com.erp.llmgateway.domain.model.FailureMode;
import com.erp.llmgateway.domain.port.EscalationRecorder;
import com.erp.llmgateway.domain.port.PerceptionPort;
import com.erp.llmgateway.domain.port.RagPort;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/**
 * Routing at the single AI choke point (invariant #2): C2 → perception-service, C3 → the
 * cascade, everything else → RAG exactly as before. The cascade's failure semantics are
 * the existing FailureMode, applied to the LLM tier.
 */
class DecisionRoutingTest {

    private static AssistRequest request(String requestClass) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("query", "Inventory discrepancy on SKU-900 ...");
        body.put("mode", "answer");
        if (requestClass != null) body.put("request_class", requestClass);
        body.put("context", Map.of("sku", "SKU-900"));
        return AssistRequest.of(body);
    }

    private static AssistResult belief(String action, boolean escalate) {
        Map<String, Object> b = new LinkedHashMap<>();
        b.put("answer", action + " — small multimodal model");
        b.put("action", action);
        b.put("confidence", escalate ? 0.55 : 0.97);
        b.put("escalate", escalate);
        b.put("reason", escalate ? "low_confidence" : null);
        b.put("share", Map.of("weight", 0.7, "tof", 0.3));
        b.put("degraded", false);
        return new AssistResult(false, b);
    }

    /** Records every call so a test can assert which tier was (not) touched. */
    static final class Calls {
        final List<AssistRequest> rag = new ArrayList<>();
        final List<AssistRequest> perception = new ArrayList<>();
        final List<String> recorded = new ArrayList<>();
    }

    private static AssistService service(Calls calls, AssistResult perceptionResult, AssistResult ragResult,
                                         FailureMode mode) {
        RagPort rag = r -> { calls.rag.add(r); return ragResult; };
        PerceptionPort perception = r -> { calls.perception.add(r); return perceptionResult; };
        EscalationRecorder recorder = (escalated, reason, failed) ->
                calls.recorded.add(escalated + "/" + reason + "/" + failed);
        return new AssistService(rag, perception, new FakeQueue(), new FakePending(), mode, recorder);
    }

    // ---------------------------------------------------------------- the route itself

    @Test
    void the_route_is_decided_by_request_class_alone() {
        assertThat(DecisionRoute.of(request("C2"))).isEqualTo(DecisionRoute.PERCEPTION);
        assertThat(DecisionRoute.of(request("c3"))).isEqualTo(DecisionRoute.CASCADE);
        assertThat(DecisionRoute.of(request("C1"))).isEqualTo(DecisionRoute.RAG);
        assertThat(DecisionRoute.of(request(null))).isEqualTo(DecisionRoute.RAG);
        assertThat(DecisionRoute.of(AssistRequest.of(Map.of("query", "where is order 7?", "mode", "extract"))))
                .isEqualTo(DecisionRoute.RAG);
    }

    @Test
    void existing_classes_never_touch_the_perception_tier() {
        Calls calls = new Calls();
        AssistResult ok = new AssistResult(false, Map.of("answer", "ADJUST"));
        AssistService svc = service(calls, belief("IGNORE", false), ok, FailureMode.FAIL_OPEN);
        svc.assist(request("C1"));
        svc.assist(AssistRequest.of(Map.of("query", "return policy?")));
        assertThat(calls.perception).isEmpty();
        assertThat(calls.rag).hasSize(2);
    }

    // ---------------------------------------------------------------- C2

    @Test
    void c2_is_answered_by_the_small_model_alone() {
        Calls calls = new Calls();
        var outcome = service(calls, belief("IGNORE", true), null, FailureMode.FAIL_OPEN).assist(request("C2"));
        assertThat(outcome.result().asResponse()).containsEntry("action", "IGNORE");
        assertThat(calls.rag).as("C2 ignores escalate: only C3 acts on it").isEmpty();
    }

    @Test
    void c2_failure_follows_the_failure_mode_like_any_other_ai_failure() {
        Calls calls = new Calls();
        var open = service(calls, AssistResult.degraded("open"), null, FailureMode.FAIL_OPEN).assist(request("C2"));
        var closed = service(calls, AssistResult.degraded("open"), null, FailureMode.FAIL_CLOSED).assist(request("C2"));
        assertThat(open.propagateFailure()).isFalse();
        assertThat(closed.propagateFailure()).isTrue();
    }

    // ---------------------------------------------------------------- C3

    @Test
    void c3_keeps_a_confident_decision_and_never_calls_the_llm() {
        Calls calls = new Calls();
        var outcome = service(calls, belief("ADJUST", false), null, FailureMode.FAIL_OPEN).assist(request("C3"));
        assertThat(outcome.result().asResponse()).containsEntry("action", "ADJUST").containsEntry("escalated", false);
        assertThat(calls.rag).isEmpty();
        assertThat(calls.recorded).containsExactly("false/null/false");
    }

    @Test
    void c3_escalates_to_the_llm_with_the_small_models_belief_attached() {
        Calls calls = new Calls();
        AssistResult llm = new AssistResult(false, Map.of("answer", "FLAG_FOR_COUNT — sensors disagree"));
        var outcome = service(calls, belief("ADJUST", true), llm, FailureMode.FAIL_OPEN).assist(request("C3"));

        assertThat(calls.rag).hasSize(1);
        Map<String, Object> sent = calls.rag.get(0).payload();
        assertThat(sent).containsEntry("mode", "escalate").containsEntry("request_class", "C3").containsKey("context");
        assertThat(sent.get("query")).isEqualTo(request("C3").query());
        @SuppressWarnings("unchecked")
        Map<String, Object> attached = (Map<String, Object>) sent.get("belief");
        assertThat(attached).containsEntry("action", "ADJUST").containsEntry("reason", "low_confidence");

        Map<String, Object> body = outcome.result().asResponse();
        assertThat(body.get("answer")).isEqualTo("FLAG_FOR_COUNT — sensors disagree");
        assertThat(body).containsEntry("escalated", true).containsEntry("escalation_reason", "low_confidence");
        assertThat(calls.recorded).containsExactly("true/low_confidence/false");
    }

    @Test
    void c3_under_fail_open_falls_back_to_the_small_models_answer_when_the_llm_is_down() {
        // An LLM outage then costs accuracy on the hard cases, not availability.
        Calls calls = new Calls();
        var outcome = service(calls, belief("ADJUST", true), AssistResult.degraded("CallNotPermittedException"),
                FailureMode.FAIL_OPEN).assist(request("C3"));
        assertThat(outcome.propagateFailure()).isFalse();
        assertThat(outcome.result().isDegraded()).isFalse();
        assertThat(outcome.result().asResponse()).containsEntry("action", "ADJUST")
                .containsEntry("escalated", false).containsEntry("escalation", "failed");
        assertThat(calls.recorded).containsExactly("true/low_confidence/true");
    }

    @Test
    void c3_under_fail_closed_propagates_an_llm_outage() {
        Calls calls = new Calls();
        var outcome = service(calls, belief("ADJUST", true), AssistResult.degraded("open"),
                FailureMode.FAIL_CLOSED).assist(request("C3"));
        assertThat(outcome.propagateFailure()).isTrue();
    }

    @Test
    void c3_with_the_small_model_down_follows_the_failure_mode_without_escalating() {
        Calls calls = new Calls();
        var outcome = service(calls, AssistResult.degraded("open"), null, FailureMode.FAIL_CLOSED).assist(request("C3"));
        assertThat(outcome.propagateFailure()).isTrue();
        assertThat(calls.rag).isEmpty();
    }

    // ---------------------------------------------------------------- async

    @Test
    void the_machine_write_classes_are_sync_only() {
        AssistService svc = service(new Calls(), null, null, FailureMode.FAIL_OPEN);
        assertThatThrownBy(() -> svc.submit(request("C2"))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> svc.submit(request("C3"))).isInstanceOf(IllegalArgumentException.class);
        assertThat(svc.submit(request("C1"))).isNotBlank();
    }
}
