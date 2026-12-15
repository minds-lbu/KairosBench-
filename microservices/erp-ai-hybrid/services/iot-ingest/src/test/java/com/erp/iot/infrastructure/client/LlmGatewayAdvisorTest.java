package com.erp.iot.infrastructure.client;

import com.erp.iot.domain.model.Action;
import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Divergence;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Sku;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Parsing the model's answer into an action. This is the C1 analogue of mock-llm's
 * deterministic extraction: a methodology-critical piece of glue that must not drift.
 */
class LlmGatewayAdvisorTest {

    @Test
    void reads_a_bare_action_token() {
        assertThat(LlmGatewayAdvisor.firstAction("ADJUST")).contains(Action.ADJUST);
        assertThat(LlmGatewayAdvisor.firstAction("FLAG_FOR_COUNT")).contains(Action.FLAG_FOR_COUNT);
        assertThat(LlmGatewayAdvisor.firstAction("IGNORE")).contains(Action.IGNORE);
    }

    @Test
    void is_case_insensitive() {
        assertThat(LlmGatewayAdvisor.firstAction("ignore — this is a pick in flight"))
                .contains(Action.IGNORE);
    }

    @Test
    void takes_the_first_mentioned_action_when_the_justification_names_another() {
        // "IGNORE — do not ADJUST" is an IGNORE. Scanning in enum order would invert it.
        assertThat(LlmGatewayAdvisor.firstAction("IGNORE — this is a pick in flight, do not ADJUST"))
                .contains(Action.IGNORE);
        assertThat(LlmGatewayAdvisor.firstAction("ADJUST. This is not a case to IGNORE."))
                .contains(Action.ADJUST);
    }

    @Test
    void distinguishes_flag_for_count_from_the_other_two() {
        assertThat(LlmGatewayAdvisor.firstAction("FLAG_FOR_COUNT: 4 units is too large to adjust"))
                .contains(Action.FLAG_FOR_COUNT);
    }

    // ---------------------------------------------------------------- the request body

    private static Discrepancy discrepancy() {
        Sku sku = Sku.of("SKU-900");
        return new Discrepancy("d-1", sku, DeviceId.of("shelf-a1"), new Divergence(sku, 12, 10.9),
                41L, Instant.parse("2026-11-21T00:00:00Z"), List.of(12.0, 11.0, 10.9), 2500L);
    }

    @Test
    void the_c1_request_is_exactly_what_it_always_was() {
        // Every collected B7 C1 number was measured against this body. Adding a field to
        // it — even one rag-service ignores — would change the bytes on the wire.
        Map<String, Object> body = LlmGatewayAdvisor.requestBody(discrepancy(), RequestClass.C1);
        assertThat(body).containsOnlyKeys("query", "mode", "request_class");
        assertThat(body).containsEntry("mode", "answer").containsEntry("request_class", "C1");
    }

    @Test
    void c2_and_c3_carry_the_class_and_the_structured_context_the_small_model_needs() {
        for (RequestClass rc : List.of(RequestClass.C2, RequestClass.C3)) {
            Map<String, Object> body = LlmGatewayAdvisor.requestBody(discrepancy(), rc);
            assertThat(body).containsEntry("request_class", rc.name()).containsKey("query");
            @SuppressWarnings("unchecked")
            Map<String, Object> ctx = (Map<String, Object>) body.get("context");
            assertThat(ctx).containsEntry("sku", "SKU-900")
                    .containsEntry("device_id", "shelf-a1")
                    .containsEntry("believed_units", 12)
                    .containsEntry("observed_units", 10.9)
                    .containsEntry("persisted_ms", 2500L)
                    .containsEntry("seq", 41L)
                    .containsEntry("recent_observations", List.of(12.0, 11.0, 10.9));
        }
    }

    @Test
    void the_prompt_is_identical_across_ai_classes_so_c3_escalations_ask_the_llm_the_c1_question() {
        assertThat(LlmGatewayAdvisor.requestBody(discrepancy(), RequestClass.C3).get("query"))
                .isEqualTo(LlmGatewayAdvisor.requestBody(discrepancy(), RequestClass.C1).get("query"));
    }

    @Test
    void an_answer_with_no_recognisable_action_yields_nothing_so_the_outage_policy_takes_over() {
        // Better to treat an unparseable answer as "the AI produced no decision" than to
        // guess: a guessed action becomes a real ERP write.
        assertThat(LlmGatewayAdvisor.firstAction("I am not sure what to do here.")).isEmpty();
        assertThat(LlmGatewayAdvisor.firstAction("")).isEmpty();
        assertThat(LlmGatewayAdvisor.firstAction(null)).isEmpty();
    }
}
