package com.erp.inventory.infrastructure.metrics;

import com.erp.inventory.domain.model.ReservationStatus;
import com.erp.inventory.domain.port.Reservations;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.context.annotation.Configuration;

/**
 * Registers the reservation-state gauges consumed by the {@code transactional}
 * indicator profile:
 *
 * <ul>
 *   <li>{@code erp_inventory_reserved_units} — units currently HELD</li>
 *   <li>{@code erp_inventory_committed_units} — units currently COMMITTED</li>
 * </ul>
 *
 * <p>Both are read through the {@link Reservations} port on scrape, so they
 * report the database's view rather than a counter that can drift from it
 * after a restart or a rollback.
 *
 * <p><b>Sweeper interaction.</b> {@code ReservationSweeper} auto-releases holds
 * past their TTL, which drains exactly the stranded state these gauges exist to
 * expose. If the sweeper interval is shorter than the observation window the
 * leak is erased before it can be sampled, so
 * {@code inventory.sweeper-interval-ms} must be recorded with any run that uses
 * them — the profile says as much in its own description.
 */
@Configuration
public class ReservationGauges {

    public ReservationGauges(MeterRegistry registry, Reservations reservations) {
        Gauge.builder("erp_inventory_reserved_units",
                      () -> reservations.unitsInStatus(ReservationStatus.HELD))
                .description("Stock units currently held by an open reservation.")
                .strongReference(true)
                .register(registry);

        Gauge.builder("erp_inventory_committed_units",
                      () -> reservations.unitsInStatus(ReservationStatus.COMMITTED))
                .description("Stock units belonging to reservations that reached COMMITTED.")
                .strongReference(true)
                .register(registry);
    }
}
