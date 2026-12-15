package com.erp.llmgateway.application;

import com.erp.llmgateway.domain.model.AssistRequest;
import com.erp.llmgateway.domain.model.AssistResult;
import com.erp.llmgateway.domain.model.DecisionRoute;
import com.erp.llmgateway.domain.model.FailureMode;
import com.erp.llmgateway.domain.port.AssistQueue;
import com.erp.llmgateway.domain.port.EscalationRecorder;
import com.erp.llmgateway.domain.port.PendingResults;
import com.erp.llmgateway.domain.port.PerceptionPort;
import com.erp.llmgateway.domain.port.RagPort;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * Application service for the AI choke point. It orchestrates both evaluated
 * architectures over ONE shared RAG pipeline ({@link RagPort}):
 *   - synchronous (Architecture A): query RAG, then apply the failure-mode policy;
 *   - event-driven (Architecture B): dispatch to the queue, poll for the result.
 * It holds no RAG/Kafka code — those are ports — so it is unit-testable with fakes.
 *
 * Machine write classes route by {@code request_class} ({@link DecisionRoute}): C2 to the
 * small multimodal model, C3 to the cascade (small model first, the LLM only when it
 * asks). Everything that existed before routes to RAG exactly as it did.
 */
public class AssistService {

    private static final PerceptionPort NO_PERCEPTION =
            r -> AssistResult.degraded("perception-service not configured");

    private final RagPort rag;
    private final PerceptionPort perception;
    private final AssistQueue queue;
    private final PendingResults pending;
    private final FailureMode failureMode;
    private final EscalationRecorder escalations;

    public AssistService(RagPort rag, AssistQueue queue, PendingResults pending, FailureMode failureMode) {
        this(rag, NO_PERCEPTION, queue, pending, failureMode, EscalationRecorder.NOOP);
    }

    public AssistService(RagPort rag, PerceptionPort perception, AssistQueue queue, PendingResults pending,
                         FailureMode failureMode, EscalationRecorder escalations) {
        this.rag = rag;
        this.perception = perception;
        this.queue = queue;
        this.pending = pending;
        this.failureMode = failureMode;
        this.escalations = escalations;
    }

    /** {@code propagateFailure} tells the web edge whether to answer 503 (fail_closed). */
    public record SyncOutcome(AssistResult result, boolean propagateFailure) {}

    /** Synchronous assist (Architecture A). Every port call is breaker-guarded and never throws. */
    public SyncOutcome assist(AssistRequest request) {
        AssistResult result = switch (DecisionRoute.of(request)) {
            case RAG -> rag.query(request);
            case PERCEPTION -> perception.decide(request);
            case CASCADE -> cascade(request);
        };
        return new SyncOutcome(result, failureMode.propagates(result));
    }

    /**
     * C3. A degraded first stage is treated exactly like a degraded C2 — the FailureMode
     * decides, nothing escalates. When the LLM tier fails after an escalation, fail_open
     * keeps the small model's answer (an outage then costs accuracy on the hard cases, not
     * availability) and fail_closed propagates, as it would for C1.
     */
    private AssistResult cascade(AssistRequest request) {
        AssistResult belief = perception.decide(request);
        if (belief.isDegraded()) return belief;
        if (!belief.wantsEscalation()) {
            escalations.record(false, null, false);
            return belief.annotated(Map.of("escalated", false));
        }
        String reason = belief.escalationReason();
        AssistResult llm = rag.query(request.escalation(summary(belief)));
        if (!llm.isDegraded()) {
            escalations.record(true, reason, false);
            Map<String, Object> extra = new LinkedHashMap<>();
            extra.put("escalated", true);
            extra.put("escalation_reason", reason);
            extra.put("c2", summary(belief));
            return llm.annotated(extra);
        }
        escalations.record(true, reason, true);
        if (failureMode == FailureMode.FAIL_OPEN) {
            Map<String, Object> extra = new LinkedHashMap<>();
            extra.put("escalated", false);
            extra.put("escalation", "failed");
            extra.put("escalation_reason", reason);
            return belief.annotated(extra);
        }
        return llm;
    }

    /** What the LLM agent (and the analysis) gets to see of the small model's decision. */
    private static Map<String, Object> summary(AssistResult belief) {
        Map<String, Object> s = new LinkedHashMap<>();
        for (String k : new String[]{"action", "confidence", "probs", "share", "present", "conflict_d2",
                "conflicted", "reason", "model"}) {
            if (belief.asResponse().containsKey(k)) s.put(k, belief.asResponse().get(k));
        }
        return s;
    }

    /**
     * Submit to the event-driven path (Architecture B); returns the correlation id.
     * C2/C3 are machine write classes whose caller (iot-ingest) is synchronous; queueing
     * them would need the cascade on the worker side too (invariant #4), so they are
     * refused rather than silently run as C1.
     */
    public String submit(AssistRequest request) {
        if (DecisionRoute.of(request) != DecisionRoute.RAG) {
            throw new IllegalArgumentException(request.requestClass() + " is sync-only (machine write class)");
        }
        String requestId = UUID.randomUUID().toString();
        queue.submit(requestId, request);
        return requestId;
    }

    /** Poll for an async result. */
    public Optional<AssistResult> poll(String requestId) { return pending.find(requestId); }

    /** Store a result arriving on assist.responses. */
    public void complete(String requestId, AssistResult result) { pending.complete(requestId, result); }
}
