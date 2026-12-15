package com.erp.iot.infrastructure.kafka;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.Divergence;
import com.erp.iot.domain.model.Sku;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** JSON shape of a discrepancy on the telemetry.discrepancy topic. */
public final class DiscrepancyCodec {

    private DiscrepancyCodec() {}

    public static Map<String, Object> toMap(Discrepancy d) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("id", d.id());
        m.put("sku", d.sku().value());
        m.put("deviceId", d.deviceId() == null ? null : d.deviceId().value());
        m.put("believedUnits", d.divergence().believedUnits());
        m.put("observedUnits", d.divergence().observedUnits());
        m.put("deltaUnits", d.divergence().deltaUnits());
        m.put("seq", d.seq());
        m.put("detectedAt", d.detectedAt() == null ? null : d.detectedAt().toString());
        m.put("recentObservations", d.recentObservations());
        m.put("persistedMillis", d.persistedMillis());
        return m;
    }

    public static Discrepancy fromMap(Map<String, Object> m) {
        Sku sku = Sku.of(String.valueOf(m.get("sku")));
        Divergence divergence = new Divergence(
                sku,
                ((Number) m.getOrDefault("believedUnits", 0)).intValue(),
                ((Number) m.getOrDefault("observedUnits", 0)).doubleValue());
        List<Double> history = new ArrayList<>();
        if (m.get("recentObservations") instanceof List<?> raw) {
            for (Object o : raw) {
                if (o instanceof Number n) history.add(n.doubleValue());
            }
        }
        Object deviceId = m.get("deviceId");
        Object detectedAt = m.get("detectedAt");
        return new Discrepancy(
                String.valueOf(m.getOrDefault("id", "")),
                sku,
                deviceId == null ? null : DeviceId.of(String.valueOf(deviceId)),
                divergence,
                ((Number) m.getOrDefault("seq", 0)).longValue(),
                detectedAt == null ? Instant.EPOCH : Instant.parse(String.valueOf(detectedAt)),
                history,
                ((Number) m.getOrDefault("persistedMillis", 0)).longValue());
    }
}
