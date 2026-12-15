package com.erp.order.domain.model;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

/**
 * Order aggregate root — the consistency boundary for an order and its lines.
 *
 * All invariants live here: totals are computed once at {@link #place} time from
 * priced lines + the customer tier discount + the shipping policy, and the
 * fulfilment state machine ({@link #confirm}, {@link #advance}, {@link #cancel})
 * only ever moves through legal transitions. Outside code holds a reference to
 * the root and calls behaviour on it — it never reaches in to mutate a line.
 * The customer is referenced by id, not by object graph.
 */
public class Order {

    private Long id;                              // null until persisted
    private final CustomerId customerId;
    private OrderStatus status;
    private final List<OrderLine> lines;
    private final Money subtotal;
    private final Money discount;
    private final Money tax;
    private final Money shipping;
    private final Money total;
    private final Instant createdAt;

    private Order(Long id, CustomerId customerId, OrderStatus status, List<OrderLine> lines,
                  Money subtotal, Money discount, Money tax, Money shipping, Money total, Instant createdAt) {
        this.id = id;
        this.customerId = customerId;
        this.status = status;
        this.lines = lines;
        this.subtotal = subtotal;
        this.discount = discount;
        this.tax = tax;
        this.shipping = shipping;
        this.total = total;
        this.createdAt = createdAt;
    }

    /**
     * Factory: build a new CREATED order from priced lines. Pricing mirrors the
     * original saga exactly: line tax is charged on the tier-discounted portion
     * of each line; the tier discount then applies to the whole subtotal; free
     * shipping is decided on the discounted subtotal.
     */
    public static Order place(CustomerId customerId, List<LineQuote> quotes,
                              Rate tierDiscount, ShippingPolicy shippingPolicy) {
        if (quotes == null || quotes.isEmpty())
            throw new IllegalArgumentException("an order needs at least one line");

        List<OrderLine> lines = new ArrayList<>();
        Money subtotal = Money.ZERO;
        Money tax = Money.ZERO;
        for (LineQuote q : quotes) {
            // tax on the tier-discounted portion of the line
            Money lineTax = q.lineSubtotal().times(tierDiscount.complement()).times(q.taxRate());
            subtotal = subtotal.plus(q.lineSubtotal());
            tax = tax.plus(lineTax);
            lines.add(OrderLine.fromQuote(q));
        }
        Money discount = subtotal.times(tierDiscount);
        Money discountedSubtotal = subtotal.minus(discount);
        Money shipping = shippingPolicy.shippingFor(discountedSubtotal);
        Money total = discountedSubtotal.plus(tax).plus(shipping);

        return new Order(null, customerId, OrderStatus.CREATED, lines,
                subtotal, discount, tax, shipping, total, Instant.now());
    }

    /** Rehydrate an existing order from persistence. */
    public static Order rehydrate(Long id, CustomerId customerId, OrderStatus status, List<OrderLine> lines,
                                  Money subtotal, Money discount, Money tax, Money shipping, Money total,
                                  Instant createdAt) {
        return new Order(id, customerId, status, new ArrayList<>(lines),
                subtotal, discount, tax, shipping, total, createdAt);
    }

    /** Attach a stock reservation to the line for {@code sku} (first unassigned match). */
    public void assignReservation(String sku, Long reservationId) {
        for (OrderLine l : lines) {
            if (l.sku().equals(sku) && l.reservationId() == null) {
                l.assignReservation(reservationId);
                return;
            }
        }
        throw new IllegalStateException("no unreserved line for sku " + sku);
    }

    /** Move CREATED → CONFIRMED once holds and credit charge have succeeded. */
    public void confirm() {
        if (status != OrderStatus.CREATED)
            throw new IllegalOrderTransition("can only confirm a CREATED order, was " + status);
        status = OrderStatus.CONFIRMED;
    }

    /**
     * Advance the fulfilment pipeline one legal step and return the new status.
     * Reaching SHIPPED means the reservations must be committed by the caller
     * (see {@link #reservationIds()}); the aggregate records the state change,
     * the application service performs the port side effect.
     */
    public OrderStatus advance() {
        if (status == OrderStatus.CANCELLED)
            throw new IllegalOrderTransition("order is cancelled");
        status = status.next();
        return status;
    }

    /** Cancel before shipment; the caller releases holds and refunds credit. */
    public void cancel() {
        if (status == OrderStatus.CANCELLED) return;   // idempotent
        if (!status.isCancellable())
            throw new IllegalOrderTransition("cannot cancel a " + status + " order");
        status = OrderStatus.CANCELLED;
    }

    public void assignId(Long id) { this.id = id; }

    public List<Long> reservationIds() {
        return lines.stream().map(OrderLine::reservationId).filter(java.util.Objects::nonNull).toList();
    }

    public Long id() { return id; }
    public CustomerId customerId() { return customerId; }
    public OrderStatus status() { return status; }
    public List<OrderLine> lines() { return List.copyOf(lines); }
    public Money subtotal() { return subtotal; }
    public Money discount() { return discount; }
    public Money tax() { return tax; }
    public Money shipping() { return shipping; }
    public Money total() { return total; }
    public Instant createdAt() { return createdAt; }
}
