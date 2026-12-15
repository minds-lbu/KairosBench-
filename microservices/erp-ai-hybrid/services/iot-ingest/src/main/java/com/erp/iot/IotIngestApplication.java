package com.erp.iot;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * iot-ingest — the Tier-2 entry point for device telemetry (Class C).
 *
 * Runs three event-driven stages, each a separate application use case so the whole
 * path is one connected trace rooted at the device:
 *
 *   HTTP /telemetry ──▶ IngestTelemetry  ──▶ telemetry.raw
 *   telemetry.raw   ──▶ DetectDiscrepancy ─▶ telemetry.discrepancy
 *   telemetry.discrepancy ──▶ ResolveDiscrepancy ──▶ inventory-service + actuation.results
 *
 * The resolver is the only place AI enters, and it enters through llm-gateway — the
 * single AI choke point (invariant #2). iot-ingest never calls rag-service.
 */
@SpringBootApplication
public class IotIngestApplication {
    public static void main(String[] args) {
        SpringApplication.run(IotIngestApplication.class, args);
    }
}
