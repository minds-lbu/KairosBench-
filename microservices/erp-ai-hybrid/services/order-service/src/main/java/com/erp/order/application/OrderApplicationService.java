package com.erp.order.application;

import com.erp.order.domain.model.*;
import com.erp.order.domain.port.*;

import java.util.ArrayList;
import java.util.List;

/**
 * Application service — orchestrates the place-order saga and the lifecycle use
 * cases. It holds no business rules of its own (those live in the {@link Order}
 * aggregate); it wires the aggregate to the outbound ports and owns the
 * transaction + compensation policy. Deliberately framework-light: the Spring
 * {@code @Transactional} wrapper lives in the infrastructure subclass/bean
 * configuration, keeping this class unit-testable with plain fakes.
 */
public class OrderApplicationService {

    private final OrderRepository orders;
    private final CustomerPort customers;
    private final ProductCatalogPort catalog;
    private final StockPort stock;
    private final OrderInfoExtractionPort extraction;
    private final ShippingPolicy shippingPolicy;
    private final SagaMetrics metrics;

    /** Wiring without metrics; the saga counters become no-ops. Used by the unit tests. */
    public OrderApplicationService(OrderRepository orders, CustomerPort customers,
                                   ProductCatalogPort catalog, StockPort stock,
                                   OrderInfoExtractionPort extraction, ShippingPolicy shippingPolicy) {
        this(orders, customers, catalog, stock, extraction, shippingPolicy, SagaMetrics.NONE);
    }

    public OrderApplicationService(OrderRepository orders, CustomerPort customers,
                                   ProductCatalogPort catalog, StockPort stock,
                                   OrderInfoExtractionPort extraction, ShippingPolicy shippingPolicy,
                                   SagaMetrics metrics) {
        this.orders = orders;
        this.customers = customers;
        this.catalog = catalog;
        this.stock = stock;
        this.extraction = extraction;
        this.shippingPolicy = shippingPolicy;
        this.metrics = metrics;
    }

    public record LineCommand(String sku, int quantity) {}
    public record PlaceOrderCommand(long customerId, List<LineCommand> lines) {}

    /** Class A — place-order saga: validate → price → persist → hold → charge → confirm. */
    public Order place(PlaceOrderCommand cmd) {
        metrics.started();
        CustomerId customerId = new CustomerId(cmd.customerId());

        // 1. customer must be ACTIVE; capture the tier discount
        CustomerPort.CustomerAccount account = customers.fetch(customerId);
        if (!account.active()) throw new CustomerNotActive("customer not active");

        // 2. price each line via the catalog ACL
        List<LineQuote> quotes = new ArrayList<>();
        for (LineCommand l : cmd.lines()) quotes.add(catalog.quote(l.sku(), l.quantity()));

        // 3. build + persist as CREATED to obtain an id for reservation ownership
        Order order = Order.place(customerId, quotes, account.tierDiscount(), shippingPolicy);
        order = orders.save(order);

        // 4. hold stock per line, then charge credit — compensate on any failure
        SagaMetrics.Step step = SagaMetrics.Step.RESERVE_STOCK;
        try {
            for (LineCommand l : cmd.lines()) {
                long reservationId = stock.reserve(l.sku(), l.quantity(), order.id());
                order.assignReservation(l.sku(), reservationId);
            }
            step = SagaMetrics.Step.CHARGE_CREDIT;
            customers.chargeCredit(customerId, order.total());
        } catch (RuntimeException e) {
            compensate(order);
            orders.delete(order);
            metrics.compensated(step);
            throw e;
        }

        // 5. confirm
        order.confirm();
        Order confirmed = orders.save(order);
        metrics.committed();
        return confirmed;
    }

    /** Advance the fulfilment pipeline; SHIPPED commits the reservations. */
    public Order advance(long id) {
        Order order = require(id);
        OrderStatus next = order.advance();
        if (next == OrderStatus.SHIPPED)
            order.reservationIds().forEach(stock::commit);
        return orders.save(order);
    }

    /** Cancel before shipment: release holds and refund the credit. */
    public Order cancel(long id) {
        Order order = require(id);
        if (order.status() != OrderStatus.CANCELLED) {
            compensate(order);
            customers.releaseCredit(order.customerId(), order.total());
            order.cancel();
            order = orders.save(order);
        }
        return order;
    }

    public Order get(long id) { return require(id); }

    public List<Order> all() { return orders.findAll(); }

    /** Class A' — NL order lookup via the AI path (same info goal as get(id)). */
    public NlLookupResult nlLookup(String query) {
        OrderInfoExtractionPort.Extraction ex = extraction.extractOrderId(query);
        if (ex.orderId().isPresent()) {
            Order order = orders.findById(ex.orderId().get()).orElse(null);
            return new NlLookupResult(false, order, ex.answer(), null);
        }
        return new NlLookupResult(true, null, ex.answer(), ex.raw());
    }

    public record NlLookupResult(boolean degraded, Order order, String answer,
                                 java.util.Map<String, Object> gatewayResponse) {}

    /** Best-effort release of every hold on an order. */
    private void compensate(Order order) {
        for (Long reservationId : order.reservationIds()) {
            try { stock.release(reservationId); }
            catch (RuntimeException ignored) { /* already released/committed */ }
        }
    }

    private Order require(long id) {
        return orders.findById(id)
                .orElseThrow(() -> new OrderNotFound("order not found: " + id));
    }
}
