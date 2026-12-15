package com.erp.iot.infrastructure.web;

import com.erp.iot.application.IngestTelemetry;
import com.erp.iot.domain.port.TelemetryLog;
import com.erp.iot.infrastructure.EnvelopeMapper;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/**
 * Inbound web adapter — the edge's uplink. MQTT terminates at the edge (edge-agent),
 * which forwards protocol-v1 envelopes here over HTTP; the edge is the protocol
 * boundary, so the core stack carries no MQTT client.
 *
 * 202 for accepted, 200 with {@code accepted:false} for a duplicate or an unsupported
 * schema version. A duplicate is not an error — QoS 1 makes it the normal case.
 */
@RestController
public class TelemetryController {

    private final IngestTelemetry ingest;
    private final TelemetryLog log;

    public TelemetryController(IngestTelemetry ingest, TelemetryLog log) {
        this.ingest = ingest;
        this.log = log;
    }

    @PostMapping("/telemetry")
    public ResponseEntity<Map<String, Object>> ingest(@RequestBody Map<String, Object> body) {
        boolean accepted;
        try {
            accepted = ingest.accept(EnvelopeMapper.fromMap(body));
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Map.of("accepted", false, "error", e.getMessage()));
        }
        return ResponseEntity.status(accepted ? HttpStatus.ACCEPTED : HttpStatus.OK)
                .body(Map.of("accepted", accepted));
    }

    @GetMapping("/telemetry/stats")
    public Map<String, Object> stats() {
        return Map.of("missing", log.missingCount());
    }
}
