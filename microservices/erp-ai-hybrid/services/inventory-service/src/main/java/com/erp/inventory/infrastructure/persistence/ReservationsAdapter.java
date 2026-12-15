package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.Reservation;
import com.erp.inventory.domain.model.ReservationStatus;
import com.erp.inventory.domain.model.Sku;
import com.erp.inventory.domain.port.Reservations;
import org.springframework.stereotype.Repository;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

@Repository
public class ReservationsAdapter implements Reservations {

    private final ReservationJpaRepo repo;

    ReservationsAdapter(ReservationJpaRepo repo) { this.repo = repo; }

    @Override public Reservation save(Reservation r) {
        JpaReservation e = r.id() == null ? new JpaReservation()
                : repo.findById(r.id()).orElseGet(JpaReservation::new);
        e.sku = r.sku().value();
        e.quantity = r.quantity();
        e.orderId = r.orderId();
        e.status = r.status();
        e.createdAt = r.createdAt();
        e.expiresAt = r.expiresAt();
        JpaReservation saved = repo.save(e);
        r.assignId(saved.id);
        return r;
    }

    @Override public Optional<Reservation> findById(long id) { return repo.findById(id).map(this::toDomain); }

    @Override public List<Reservation> findHeldExpiredBefore(Instant cutoff) {
        return repo.findByStatusAndExpiresAtBefore(ReservationStatus.HELD, cutoff)
                .stream().map(this::toDomain).toList();
    }

    @Override public long unitsInStatus(ReservationStatus status) {
        return repo.sumQuantityByStatus(status);
    }

    private Reservation toDomain(JpaReservation e) {
        return Reservation.rehydrate(e.id, new Sku(e.sku), e.quantity, e.orderId, e.status, e.createdAt, e.expiresAt);
    }
}
