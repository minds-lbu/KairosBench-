package com.erp.iot.domain.port;

import com.erp.iot.domain.model.TelemetryEnvelope;

/** Outbound port to the telemetry.raw topic. */
public interface TelemetryPublisher {
    void publishRaw(TelemetryEnvelope envelope);
}
