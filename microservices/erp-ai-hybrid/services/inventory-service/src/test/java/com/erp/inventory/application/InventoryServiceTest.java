package com.erp.inventory.application;

import com.erp.inventory.domain.model.*;
import com.erp.inventory.domain.port.*;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.stream.Collectors;

import static org.assertj.core.api.Assertions.*;

/** Outside-in test of the inventory use cases against in-memory port fakes. */
class InventoryServiceTest {

    private FakeStock stock;
    private FakeReservations reservations;
    private FakeMovements ledger;
    private InventoryService svc;

    @BeforeEach
    void setUp() {
        stock = new FakeStock();
        reservations = new FakeReservations();
        ledger = new FakeMovements();
        svc = new InventoryService(stock, reservations, ledger, Duration.ofMinutes(15));
        svc.upsert("SKU-1", 10, "MAIN", 0);
    }

    @Test
    void reserveHoldsStockAndWritesLedger() {
        var res = svc.reserve("SKU-1", 3, "order-1");
        assertThat(res.remainingAvailable()).isEqualTo(7);
        assertThat(res.reservation().status()).isEqualTo(ReservationStatus.HELD);
        assertThat(ledger.types("SKU-1")).containsExactly(StockMovement.Type.RESERVE);
    }

    @Test
    void reserveBeyondAvailableIsRejectedAndLeavesStockUntouched() {
        assertThatThrownBy(() -> svc.reserve("SKU-1", 99, "order-1")).isInstanceOf(InsufficientStock.class);
        assertThat(svc.get("SKU-1").available()).isEqualTo(10);
    }

    @Test
    void reserveUnknownSkuIs404() {
        assertThatThrownBy(() -> svc.reserve("NOPE", 1, null)).isInstanceOf(StockNotFound.class);
    }

    @Test
    void releaseReturnsStockAndRecordsMovement() {
        long id = svc.reserve("SKU-1", 4, "o").reservation().id();
        var t = svc.release(id);
        assertThat(t.available()).isEqualTo(10);
        assertThat(t.reservation().status()).isEqualTo(ReservationStatus.RELEASED);
        assertThat(ledger.types("SKU-1")).containsExactly(StockMovement.Type.RESERVE, StockMovement.Type.RELEASE);
    }

    @Test
    void commitRemovesOnHand() {
        long id = svc.reserve("SKU-1", 4, "o").reservation().id();
        var t = svc.commit(id);
        assertThat(t.onHand()).isEqualTo(6);
        assertThat(t.available()).isEqualTo(6);
        assertThat(t.reservation().status()).isEqualTo(ReservationStatus.COMMITTED);
    }

    @Test
    void doubleReleaseIsRejected() {
        long id = svc.reserve("SKU-1", 4, "o").reservation().id();
        svc.release(id);
        assertThatThrownBy(() -> svc.release(id)).isInstanceOf(IllegalReservationState.class);
    }

    @Test
    void sweepExpiredReleasesStrandedHolds() {
        // a reservation already past TTL
        InventoryService shortTtl = new InventoryService(stock, reservations, ledger, Duration.ofSeconds(-1));
        long id = shortTtl.reserve("SKU-1", 5, "o").reservation().id();
        assertThat(svc.get("SKU-1").available()).isEqualTo(5);

        int swept = svc.sweepExpired();
        assertThat(swept).isEqualTo(1);
        assertThat(svc.get("SKU-1").available()).isEqualTo(10);          // returned
        assertThat(svc.reservation(id).status()).isEqualTo(ReservationStatus.EXPIRED);
        assertThat(ledger.types("SKU-1")).contains(StockMovement.Type.EXPIRE);
    }

    // ---- fakes ----

    static class FakeStock implements StockItems {
        final Map<String, StockItem> byId = new LinkedHashMap<>();
        long seq = 0;
        public Optional<StockItem> findBySku(Sku sku) {
            return byId.values().stream().filter(s -> s.sku().equals(sku)).findFirst();
        }
        public Optional<StockItem> findForUpdate(Sku sku) { return findBySku(sku); }
        public StockItem save(StockItem item) {
            if (item.id() == null) item.assignId(++seq);
            byId.put(String.valueOf(item.id()), item);
            return item;
        }
        public List<StockItem> findAll() { return new ArrayList<>(byId.values()); }
    }

    static class FakeReservations implements Reservations {
        final Map<Long, Reservation> byId = new LinkedHashMap<>();
        long seq = 0;
        public Reservation save(Reservation r) {
            if (r.id() == null) r.assignId(++seq);
            byId.put(r.id(), r);
            return r;
        }
        public Optional<Reservation> findById(long id) { return Optional.ofNullable(byId.get(id)); }
        public List<Reservation> findHeldExpiredBefore(Instant cutoff) {
            return byId.values().stream().filter(r -> r.isExpiredAt(cutoff)).toList();
        }
        public long unitsInStatus(ReservationStatus status) {
            return byId.values().stream().filter(r -> r.status() == status)
                    .mapToLong(Reservation::quantity).sum();
        }
    }

    static class FakeMovements implements Movements {
        final List<StockMovement> all = new ArrayList<>();
        long seq = 0;
        public StockMovement append(StockMovement m) { m.assignId(++seq); all.add(m); return m; }
        public List<StockMovement> findBySkuNewestFirst(Sku sku) {
            var list = all.stream().filter(m -> m.sku().equals(sku)).collect(Collectors.toList());
            Collections.reverse(list);
            return list;
        }
        List<StockMovement.Type> types(String sku) {
            return all.stream().filter(m -> m.sku().value().equals(sku)).map(StockMovement::type).toList();
        }
    }
}
