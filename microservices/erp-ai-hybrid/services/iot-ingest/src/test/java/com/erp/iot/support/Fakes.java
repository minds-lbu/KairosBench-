package com.erp.iot.support;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.model.Discrepancy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.Resolution;
import com.erp.iot.domain.model.Sku;
import com.erp.iot.domain.model.TelemetryEnvelope;
import com.erp.iot.domain.port.AiAdvisor;
import com.erp.iot.domain.port.DiscrepancyPublisher;
import com.erp.iot.domain.port.ResolutionPublisher;
import com.erp.iot.domain.port.StockActuator;
import com.erp.iot.domain.port.StockBelief;
import com.erp.iot.domain.port.TelemetryLog;
import com.erp.iot.domain.port.TelemetryPublisher;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

/**
 * In-memory test doubles for every outbound port. The application layer is
 * framework-light by design, so its use cases run here with no Spring context, no
 * Kafka, and no HTTP — which is what keeps the decision logic fast to test.
 */
public final class Fakes {

    private Fakes() {}

    /** A clock the test moves by hand — for the divergence-persistence assertions. */
    public static final class MutableClock extends Clock {
        private Instant now;

        public MutableClock(Instant start) { this.now = start; }

        public void advanceMillis(long millis) { now = now.plusMillis(millis); }

        @Override public ZoneId getZone() { return ZoneId.of("UTC"); }
        @Override public Clock withZone(ZoneId zone) { return this; }
        @Override public Instant instant() { return now; }
    }

    public static final class InMemoryLog implements TelemetryLog {
        private final Set<String> seen = new HashSet<>();
        public long missing;

        @Override
        public boolean recordIfNew(DeviceId deviceId, long seq) {
            return seen.add(deviceId.value() + "#" + seq);
        }

        @Override public long missingCount() { return missing; }
    }

    public static final class RecordingTelemetry implements TelemetryPublisher {
        public final List<TelemetryEnvelope> published = new ArrayList<>();

        @Override public void publishRaw(TelemetryEnvelope envelope) { published.add(envelope); }
    }

    public static final class RecordingDiscrepancies implements DiscrepancyPublisher {
        public final List<Discrepancy> published = new ArrayList<>();

        @Override public void publish(Discrepancy discrepancy) { published.add(discrepancy); }
    }

    public static final class StubBelief implements StockBelief {
        private final Map<String, Integer> onHand = new HashMap<>();

        public StubBelief with(String sku, int units) {
            onHand.put(Sku.of(sku).value(), units);
            return this;
        }

        @Override public Optional<Integer> onHand(Sku sku) {
            return Optional.ofNullable(onHand.get(sku.value()));
        }
    }

    public static final class RecordingActuator implements StockActuator {

        /** {@code kind} distinguishes a book correction from a raised recount. */
        public record Write(String sku, int units, String reason, String kind, String decisionId) {}

        public final List<Write> writes = new ArrayList<>();

        /** Every actuation, of either kind — what "did this decision write?" means. */
        public List<Write> corrections() {
            return writes.stream().filter(w -> "CORRECT".equals(w.kind())).toList();
        }

        public List<Write> counts() {
            return writes.stream().filter(w -> "COUNT".equals(w.kind())).toList();
        }

        @Override
        public Optional<String> correct(Sku sku, DeviceId device, int units, String reason, String decisionId) {
            writes.add(new Write(sku.value(), units, reason, "CORRECT", decisionId));
            return Optional.of("doc-" + writes.size());
        }

        @Override
        public Optional<String> openCount(Sku sku, DeviceId device, int units, String reason, String decisionId) {
            writes.add(new Write(sku.value(), units, reason, "COUNT", decisionId));
            return Optional.of("count-" + writes.size());
        }
    }

    /** An advisor whose answer — or silence — the test dictates. */
    public static final class StubAdvisor implements AiAdvisor {
        private Optional<Resolution> answer = Optional.empty();
        public int calls;

        public StubAdvisor answering(Resolution resolution) {
            this.answer = Optional.of(resolution);
            return this;
        }

        /** The AI layer produced nothing usable — unreachable, degraded, or unparseable. */
        public StubAdvisor silent() {
            this.answer = Optional.empty();
            return this;
        }

        @Override public Optional<Resolution> advise(Discrepancy discrepancy) {
            calls++;
            return answer;
        }
    }

    public static final class RecordingResults implements ResolutionPublisher {
        public record Row(Discrepancy discrepancy, Resolution resolution, RequestClass requestClass) {}

        public final List<Row> rows = new ArrayList<>();

        @Override
        public void publish(Discrepancy discrepancy, Resolution resolution, RequestClass requestClass) {
            rows.add(new Row(discrepancy, resolution, requestClass));
        }

        public Resolution last() { return rows.get(rows.size() - 1).resolution(); }
    }
}
