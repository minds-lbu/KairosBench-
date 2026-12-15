package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.Reservation;
import com.erp.inventory.domain.model.ReservationStatus;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

/** Outbound port for {@link Reservation} persistence. */
public interface Reservations {
    Reservation save(Reservation reservation);
    Optional<Reservation> findById(long id);
    /** HELD reservations whose TTL elapsed before {@code cutoff} (sweeper input). */
    List<Reservation> findHeldExpiredBefore(Instant cutoff);

    /**
     * Total units currently in the given reservation state. Backs the
     * {@code erp_inventory_*_units} gauges of the transactional profile, whose
     * point is that stranded stock is invisible to every request-scoped
     * indicator.
     */
    long unitsInStatus(ReservationStatus status);
}
