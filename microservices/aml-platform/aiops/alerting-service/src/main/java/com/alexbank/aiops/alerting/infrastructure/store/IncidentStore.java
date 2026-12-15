package com.alexbank.aiops.alerting.infrastructure.store;

import com.alexbank.aiops.alerting.domain.Incident;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;

@Component
public class IncidentStore {


    /**
     * Ring-buffer capacity, overridable with AIOPS_STORE_MAX_SIZE.
     *
     * It was 100. A trial window in the evaluation harness is sixteen minutes
     * and the harness reads this store after the window closes; under load the
     * platform produced around a hundred incidents a minute, so the buffer held
     * roughly the last sixty seconds and every record from inside the fault
     * window had already been evicted. The harness asked for 500, received the
     * whole buffer, and computed `saturated = returned >= 500` -- reporting a
     * maximally truncated read as an untruncated one.
     *
     * This is a demonstration store, not a database, so the fix is headroom
     * rather than persistence: 20000 records is about three hours at the rate
     * above. If a campaign ever needs more, raise the environment variable
     * rather than editing this.
     */
    private final int maxSize;

    private final Deque<Incident> store = new ArrayDeque<>();

    public IncidentStore(
            @Value("${aiops.store.max-size:20000}") int maxSize) {
        this.maxSize = maxSize;
    }

    public synchronized void add(Incident incident) {
        if (store.size() >= maxSize) {
            store.pollFirst();
        }
        store.addLast(incident);
    }

    public synchronized List<Incident> getRecent(int limit) {
        List<Incident> all = new ArrayList<>(store);
        int from = Math.max(0, all.size() - limit);
        // Return newest first
        List<Incident> slice = new ArrayList<>(all.subList(from, all.size()));
        java.util.Collections.reverse(slice);
        return slice;
    }
}
