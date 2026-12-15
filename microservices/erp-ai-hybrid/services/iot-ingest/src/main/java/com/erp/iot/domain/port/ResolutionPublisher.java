package com.erp.iot.domain.port;

import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;

/**
 * Outbound port to actuation.results — the topic the harness scores against.
 *
 * Note the dependency direction: iot-ingest publishes its decisions and knows nothing
 * about who reads them. device-sim (the oracle) consumes this topic. The system under
 * study must never depend on the measurement instrument.
 */
public interface ResolutionPublisher {
    void publish(Discrepancy discrepancy, Resolution resolution, RequestClass requestClass);
}
