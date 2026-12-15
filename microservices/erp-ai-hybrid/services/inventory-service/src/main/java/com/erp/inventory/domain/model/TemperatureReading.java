package com.erp.inventory.domain.model;

import java.time.Instant;

/** One probe sample. Ordering is by time; the reading itself carries no policy. */
public record TemperatureReading(Instant at, Celsius temperature) {
    public TemperatureReading {
        if (at == null) throw new IllegalArgumentException("reading timestamp required");
        if (temperature == null) throw new IllegalArgumentException("temperature required");
    }
}
