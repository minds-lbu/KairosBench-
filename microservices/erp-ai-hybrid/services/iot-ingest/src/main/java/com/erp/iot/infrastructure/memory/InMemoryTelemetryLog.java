package com.erp.iot.infrastructure.memory;

import com.erp.iot.domain.model.DeviceId;
import com.erp.iot.domain.port.TelemetryLog;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.HashSet;
import java.util.Map;
import java.util.NavigableSet;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;

/**
 * In-memory, bounded-window duplicate detection — the core-side backstop behind the
 * edge's own dedupe. Bounded on purpose: a replay older than the window is
 * indistinguishable from a new message, so this is at-least-once with a window, not
 * exactly-once. State is per-instance and does not survive a restart, which is correct
 * for a measurement run and stated rather than hidden.
 */
@Component
public class InMemoryTelemetryLog implements TelemetryLog {

    private final int window;
    private final Map<String, DeviceState> devices = new ConcurrentHashMap<>();

    public InMemoryTelemetryLog(@Value("${iot.dedupe-window:512}") int window) {
        this.window = window;
    }

    @Override
    public boolean recordIfNew(DeviceId deviceId, long seq) {
        DeviceState state = devices.computeIfAbsent(deviceId.value(), k -> new DeviceState());
        synchronized (state) {
            if (state.seen.contains(seq)) return false;
            state.seen.add(seq);
            state.order.addLast(seq);
            while (state.order.size() > window) {
                state.seen.remove(state.order.removeFirst());
            }
            if (state.high == null) {
                state.high = seq;
            } else if (seq > state.high) {
                long gap = seq - state.high - 1;
                if (gap > window) {
                    // A jump wider than the window is a device restart or a second
                    // producer numbering the same device in its own sequence space —
                    // not something we can chase message by message. Enumerating it
                    // boxed a Long per step and exhausted the heap; the loss is real,
                    // so it is counted here rather than listed.
                    state.settledLost += gap;
                } else {
                    for (long s = state.high + 1; s < seq; s++) state.missing.add(s);
                }
                state.high = seq;
            } else {
                state.missing.remove(seq);   // a replayed message arriving late
            }
            // Bound the open-gap set exactly as the dedupe window is bounded. A late
            // arrival that far behind could not be recognised as a replay anyway, so
            // the oldest open gaps are settled as lost instead of accumulating.
            while (state.missing.size() > window) {
                state.missing.remove(state.missing.first());
                state.settledLost++;
            }
            return true;
        }
    }

    /** How many sequence numbers are held individually — the memory bound, for tests. */
    long trackedGapCount() {
        return devices.values().stream().mapToLong(s -> {
            synchronized (s) { return s.missing.size(); }
        }).sum();
    }

    @Override
    public long missingCount() {
        return devices.values().stream().mapToLong(s -> {
            synchronized (s) { return s.missing.size() + s.settledLost; }
        }).sum();
    }

    private static final class DeviceState {
        private final Set<Long> seen = new HashSet<>();
        private final Deque<Long> order = new ArrayDeque<>();
        /** Sorted so the oldest open gap is the one evicted when the set is trimmed. */
        private final NavigableSet<Long> missing = new TreeSet<>();
        /** Losses no longer tracked individually: oversized jumps and evicted gaps. */
        private long settledLost;
        private Long high;
    }
}
