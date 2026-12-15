package com.erp.iot.infrastructure;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Quality;
import com.erp.iot.domain.model.Reading;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.TelemetryEnvelope;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Wire ↔ domain translation for protocol-v1 envelopes.
 *
 * Lenient on absent optional fields, strict on the ones the domain requires — a
 * malformed envelope must fail here at the boundary, not halfway down the pipeline.
 * The {@code sku} currently travels in the envelope; once the physical rig lands it
 * will instead be resolved from devices/registry/devices.yaml by device_id.
 */
public final class EnvelopeMapper {

    private EnvelopeMapper() {}

    public static TelemetryEnvelope fromMap(Map<String, Object> body) {
        if (body == null) throw new IllegalArgumentException("envelope body required");
        return new TelemetryEnvelope(
                intOf(body.get("schema_version"), 0),
                DeviceId.of(stringOf(body.get("device_id"), "")),
                stringOf(body.get("fw_version"), "unknown"),
                body.get("sku") == null ? null : Sku.of(stringOf(body.get("sku"), "")),
                longOf(body.get("seq"), 0L),
                stringOf(body.get("sent_at"), ""),
                stringOf(body.get("traceparent"), ""),
                readings(body.get("readings")));
    }

    public static Map<String, Object> toMap(TelemetryEnvelope envelope) {
        List<Map<String, Object>> readings = new ArrayList<>();
        for (Reading r : envelope.readings()) {
            readings.add(Map.of("stream", r.stream(), "value", r.value(),
                    "unit", r.unit() == null ? "" : r.unit(),
                    "quality", r.quality().name().toLowerCase(), "samples", r.samples()));
        }
        Map<String, Object> out = new java.util.LinkedHashMap<>();
        out.put("schema_version", envelope.schemaVersion());
        out.put("device_id", envelope.deviceId().value());
        out.put("fw_version", envelope.fwVersion());
        out.put("sku", envelope.sku() == null ? null : envelope.sku().value());
        out.put("seq", envelope.seq());
        out.put("sent_at", envelope.sentAt());
        out.put("traceparent", envelope.traceparent());
        out.put("readings", readings);
        return out;
    }

    @SuppressWarnings("unchecked")
    private static List<Reading> readings(Object raw) {
        if (!(raw instanceof List<?> list)) return List.of();
        List<Reading> out = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> map)) continue;
            Map<String, Object> m = (Map<String, Object>) map;
            out.add(new Reading(
                    stringOf(m.get("stream"), ""),
                    doubleOf(m.get("value"), 0.0),
                    stringOf(m.get("unit"), ""),
                    Quality.from(stringOf(m.get("quality"), "ok")),
                    intOf(m.get("samples"), 1)));
        }
        return out;
    }

    private static String stringOf(Object v, String fallback) {
        return v == null ? fallback : String.valueOf(v);
    }

    private static int intOf(Object v, int fallback) {
        return v instanceof Number n ? n.intValue() : fallback;
    }

    private static long longOf(Object v, long fallback) {
        return v instanceof Number n ? n.longValue() : fallback;
    }

    private static double doubleOf(Object v, double fallback) {
        return v instanceof Number n ? n.doubleValue() : fallback;
    }
}
