package com.erp.llmgateway.infrastructure.web;

import com.erp.llmgateway.application.AssistService;
import com.erp.llmgateway.application.AssistService.SyncOutcome;
import com.erp.llmgateway.domain.model.AssistRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

/**
 * Inbound web adapter for the assist endpoints — thin. Preserves the original
 * /v1/assist contract: sync assist (200, or 503 under fail_closed when degraded),
 * async submit (returns a correlation id), and poll (202 PENDING / 200 result).
 */
@RestController
@RequestMapping("/v1/assist")
public class AssistController {

    private final AssistService assist;

    public AssistController(AssistService assist) { this.assist = assist; }

    /** Synchronous path (Architecture A). */
    @PostMapping
    public ResponseEntity<Map<String, Object>> assist(@RequestBody Map<String, Object> body) {
        SyncOutcome outcome = assist.assist(AssistRequest.of(body));
        HttpStatus status = outcome.propagateFailure() ? HttpStatus.SERVICE_UNAVAILABLE : HttpStatus.OK;
        return ResponseEntity.status(status).body(outcome.result().asResponse());
    }

    /** Asynchronous submit (Architecture B): enqueue and return a correlation id. */
    @PostMapping("/async")
    public ResponseEntity<Map<String, String>> submit(@RequestBody Map<String, Object> body) {
        try {
            String requestId = assist.submit(AssistRequest.of(body));
            return ResponseEntity.ok(Map.of("requestId", requestId, "status", "PENDING"));
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Map.of("error", String.valueOf(e.getMessage())));
        }
    }

    @GetMapping("/async/{requestId}")
    public ResponseEntity<Map<String, Object>> poll(@PathVariable String requestId) {
        return assist.poll(requestId)
                .map(r -> ResponseEntity.ok(r.asResponse()))
                .orElseGet(() -> ResponseEntity.status(HttpStatus.ACCEPTED)
                        .body(Map.of("requestId", requestId, "status", "PENDING")));
    }
}
