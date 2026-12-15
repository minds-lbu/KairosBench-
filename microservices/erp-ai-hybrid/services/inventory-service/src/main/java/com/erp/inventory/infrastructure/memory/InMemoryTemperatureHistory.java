package com.erp.inventory.infrastructure.memory;

import com.erp.inventory.domain.model.BatchNumber;
import com.erp.inventory.domain.model.TemperatureReading;
import com.erp.inventory.domain.port.TemperatureHistory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Comparator;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Probe history as a bounded in-memory ring per batch, fed by the IoT tier.
 *
 * <p><b>Deliberately not persisted.</b> Probe samples are high-rate telemetry; writing
 * them to the ERP database would put a device data stream into the system of record, and
 * only the <em>verdict</em> — a quarantine, a release, a write-off — belongs there. It is
 * the same separation the design applies to the knowledge index: project decisions, not
 * readings.
 *
 * <p>Consequence to state in any run manifest: exposure history does not survive a
 * restart, so a cold-chain assessment immediately after one sees an empty window.
 */
@Component
public class InMemoryTemperatureHistory implements TemperatureHistory {

    private final Map<BatchNumber, Deque<TemperatureReading>> byBatch = new ConcurrentHashMap<>();
    private final int capacity;

    public InMemoryTemperatureHistory(@Value("${inventory.cold-chain.history-size:512}") int capacity) {
        this.capacity = capacity;
    }

    public void record(BatchNumber batch, TemperatureReading reading) {
        Deque<TemperatureReading> readings = byBatch.computeIfAbsent(batch, b -> new ArrayDeque<>());
        synchronized (readings) {
            readings.addLast(reading);
            while (readings.size() > capacity) readings.removeFirst();
        }
    }

    @Override public List<TemperatureReading> forBatch(BatchNumber batch, Instant since) {
        Deque<TemperatureReading> readings = byBatch.get(batch);
        if (readings == null) return List.of();
        synchronized (readings) {
            return readings.stream()
                    .filter(r -> !r.at().isBefore(since))
                    .sorted(Comparator.comparing(TemperatureReading::at))
                    .toList();
        }
    }

    public int size(BatchNumber batch) {
        Deque<TemperatureReading> readings = byBatch.get(batch);
        return readings == null ? 0 : readings.size();
    }
}
