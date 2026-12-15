package com.erp.inventory.domain.model;

import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;

import static org.assertj.core.api.Assertions.*;

class ReservationTest {

    private Reservation held() {
        return Reservation.hold(new Sku("SKU-1"), 2, "order-1", Duration.ofMinutes(15));
    }

    @Test
    void opensInHeldStateWithTtl() {
        Reservation r = held();
        assertThat(r.status()).isEqualTo(ReservationStatus.HELD);
        assertThat(r.expiresAt()).isAfter(r.createdAt());
    }

    @Test
    void releaseCommitExpireOnlyLegalFromHeld() {
        Reservation r = held();
        r.release();
        assertThat(r.status()).isEqualTo(ReservationStatus.RELEASED);
        assertThatThrownBy(r::commit).isInstanceOf(IllegalReservationState.class);
        assertThatThrownBy(r::expire).isInstanceOf(IllegalReservationState.class);
    }

    @Test
    void committedIsTerminal() {
        Reservation r = held();
        r.commit();
        assertThat(r.status()).isEqualTo(ReservationStatus.COMMITTED);
        assertThatThrownBy(r::release).isInstanceOf(IllegalReservationState.class);
    }

    @Test
    void isExpiredOnlyWhenHeldAndPastTtl() {
        Reservation r = Reservation.hold(new Sku("SKU-1"), 1, null, Duration.ofSeconds(-1));
        assertThat(r.isExpiredAt(Instant.now())).isTrue();
        r.expire();
        assertThat(r.isExpiredAt(Instant.now())).isFalse();   // no longer HELD
    }
}
