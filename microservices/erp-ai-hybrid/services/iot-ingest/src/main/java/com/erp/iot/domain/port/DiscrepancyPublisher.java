package com.erp.iot.domain.port;

import com.erp.iot.domain.model.Discrepancy;

/** Outbound port to the telemetry.discrepancy topic. */
public interface DiscrepancyPublisher {
    void publish(Discrepancy discrepancy);
}
