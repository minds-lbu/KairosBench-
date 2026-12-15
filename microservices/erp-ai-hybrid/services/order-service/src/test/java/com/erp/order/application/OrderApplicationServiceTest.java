package com.erp.order.application;

import com.erp.order.domain.model.*;
import com.erp.order.domain.port.*;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.*;

import static org.assertj.core.api.Assertions.*;

/**
 * Outside-in test of the place-order saga and lifecycle use cases, driven
 * against hand-written in-memory fakes of the outbound ports (GOOS: fake the
 * roles you own). No Spring context, no DB — fast unit-level coverage of the
 * orchestration + compensation policy.
 */
class OrderApplicationServiceTest {

    private FakeOrders orders;
    private FakeCustomers customers;
    private FakeCatalog catalog;
    private FakeStock stock;
    private FakeExtraction extraction;
    private OrderApplicationService svc;

    private static final ShippingPolicy POLICY = new ShippingPolicy(Money.of("50.00"), Money.of("5.00"));

    @BeforeEach
    void setUp() {
        orders = new FakeOrders();
        customers = new FakeCustomers();
        catalog = new FakeCatalog();
        stock = new FakeStock();
        extraction = new FakeExtraction();
        svc = new OrderApplicationService(orders, customers, catalog, stock, extraction, POLICY);
    }

    private OrderApplicationService.PlaceOrderCommand oneLine() {
        return new OrderApplicationService.PlaceOrderCommand(1,
                List.of(new OrderApplicationService.LineCommand("SKU-100", 1)));
    }

    @Test
    void placeHappyPath_confirmsChargesAndHoldsStock() {
        Order o = svc.place(oneLine());

        assertThat(o.status()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(o.id()).isNotNull();
        assertThat(stock.reserved).containsKey("SKU-100");
        assertThat(o.reservationIds()).hasSize(1);
        assertThat(customers.charged).isEqualTo(o.total());
        assertThat(stock.released).isEmpty();
    }

    @Test
    void placeForInactiveCustomer_rejectedBeforeAnyReservation() {
        customers.active = false;
        assertThatThrownBy(() -> svc.place(oneLine())).isInstanceOf(CustomerNotActive.class);
        assertThat(stock.reserved).isEmpty();
        assertThat(orders.store).isEmpty();
    }

    @Test
    void creditDecline_compensatesReleasesHoldsAndDeletesOrder() {
        customers.declineCredit = true;
        assertThatThrownBy(() -> svc.place(oneLine())).isInstanceOf(RuntimeException.class);

        assertThat(stock.released).hasSize(1);            // the hold was released
        assertThat(stock.released).containsExactlyElementsOf(stock.allReservationIds());
        assertThat(orders.store).isEmpty();               // rolled back
    }

    @Test
    void reserveFailureMidway_releasesEarlierHolds() {
        stock.failOnSku = "SKU-B";
        var cmd = new OrderApplicationService.PlaceOrderCommand(1, List.of(
                new OrderApplicationService.LineCommand("SKU-A", 1),
                new OrderApplicationService.LineCommand("SKU-B", 1)));

        assertThatThrownBy(() -> svc.place(cmd)).isInstanceOf(RuntimeException.class);
        assertThat(stock.released).hasSize(1);            // SKU-A hold released
        assertThat(orders.store).isEmpty();
    }

    @Test
    void advanceToShipped_commitsReservations() {
        Order o = svc.place(oneLine());
        svc.advance(o.id());  // PICKING
        svc.advance(o.id());  // PACKED
        Order shipped = svc.advance(o.id());  // SHIPPED

        assertThat(shipped.status()).isEqualTo(OrderStatus.SHIPPED);
        assertThat(stock.committed).containsExactlyElementsOf(o.reservationIds());
    }

    @Test
    void cancel_releasesHoldsAndRefundsCredit() {
        Order o = svc.place(oneLine());
        Money total = o.total();
        Order cancelled = svc.cancel(o.id());

        assertThat(cancelled.status()).isEqualTo(OrderStatus.CANCELLED);
        assertThat(stock.released).hasSize(1);
        assertThat(customers.refunded).isEqualTo(total);
    }

    @Test
    void nlLookup_withExtractedId_returnsOrderNonDegraded() {
        Order o = svc.place(oneLine());
        extraction.orderId = o.id();

        var r = svc.nlLookup("status of order " + o.id() + "?");
        assertThat(r.degraded()).isFalse();
        assertThat(r.order().id()).isEqualTo(o.id());
    }

    @Test
    void nlLookup_withoutExtraction_isDegraded() {
        extraction.orderId = null;
        var r = svc.nlLookup("what is the weather?");
        assertThat(r.degraded()).isTrue();
        assertThat(r.order()).isNull();
    }

    // ---- fakes ----

    static class FakeOrders implements OrderRepository {
        final Map<Long, Order> store = new LinkedHashMap<>();
        long seq = 0;
        public Order save(Order o) {
            if (o.id() == null) o.assignId(++seq);
            store.put(o.id(), o);
            return o;
        }
        public Optional<Order> findById(long id) { return Optional.ofNullable(store.get(id)); }
        public List<Order> findAll() { return new ArrayList<>(store.values()); }
        public void delete(Order o) { if (o.id() != null) store.remove(o.id()); }
    }

    static class FakeCustomers implements CustomerPort {
        boolean active = true;
        boolean declineCredit = false;
        Money charged, refunded;
        public CustomerAccount fetch(CustomerId id) { return new CustomerAccount(active, Rate.of("0.10")); }
        public void chargeCredit(CustomerId id, Money amount) {
            if (declineCredit) throw new RuntimeException("credit declined");
            charged = amount;
        }
        public void releaseCredit(CustomerId id, Money amount) { refunded = amount; }
    }

    static class FakeCatalog implements ProductCatalogPort {
        public LineQuote quote(String sku, int qty) {
            return new LineQuote(sku, qty, Money.of("100.00"), Rate.ZERO, Money.of("100.00"), Rate.of("0.10"));
        }
    }

    static class FakeStock implements StockPort {
        final Map<String, Long> reserved = new LinkedHashMap<>();
        final List<Long> released = new ArrayList<>();
        final List<Long> committed = new ArrayList<>();
        long seq = 0;
        String failOnSku;
        public long reserve(String sku, int qty, long orderId) {
            if (sku.equals(failOnSku)) throw new RuntimeException("out of stock: " + sku);
            long id = ++seq;
            reserved.put(sku, id);
            return id;
        }
        public void commit(long id) { committed.add(id); }
        public void release(long id) { released.add(id); }
        List<Long> allReservationIds() { return new ArrayList<>(reserved.values()); }
    }

    static class FakeExtraction implements OrderInfoExtractionPort {
        Long orderId;
        public Extraction extractOrderId(String query) {
            return new Extraction(Optional.ofNullable(orderId), "answer", Map.of("raw", true));
        }
    }
}
