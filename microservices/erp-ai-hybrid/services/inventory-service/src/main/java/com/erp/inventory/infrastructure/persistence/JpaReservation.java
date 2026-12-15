package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.ReservationStatus;
import jakarta.persistence.*;

import java.time.Instant;

@Entity
@Table(name = "reservations")
public class JpaReservation {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
    Long id;
    String sku;
    int quantity;
    String orderId;
    @Enumerated(EnumType.STRING) ReservationStatus status = ReservationStatus.HELD;
    Instant createdAt;
    Instant expiresAt;

    public JpaReservation() {}
}
