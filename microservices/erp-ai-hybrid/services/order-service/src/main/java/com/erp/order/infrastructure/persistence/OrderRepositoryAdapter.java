package com.erp.order.infrastructure.persistence;

import com.erp.order.domain.model.*;
import com.erp.order.domain.port.OrderRepository;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;

/**
 * Adapter implementing the domain {@link OrderRepository} port over Spring Data
 * JPA. Maps between the {@link Order} aggregate and {@link JpaOrderEntity},
 * keeping JPA out of the domain. On update it mutates the managed entity in
 * place (rather than replacing the line collection) so line rows are not
 * duplicated across the saga's two saves.
 */
@Repository
public class OrderRepositoryAdapter implements OrderRepository {

    private final SpringDataOrderRepo repo;

    public OrderRepositoryAdapter(SpringDataOrderRepo repo) { this.repo = repo; }

    @Override
    public Order save(Order order) {
        JpaOrderEntity e = order.id() == null
                ? new JpaOrderEntity()
                : repo.findById(order.id()).orElseGet(JpaOrderEntity::new);

        e.customerId = order.customerId().value();
        e.status = order.status().name();
        e.subtotal = order.subtotal().amount();
        e.discount = order.discount().amount();
        e.tax = order.tax().amount();
        e.shipping = order.shipping().amount();
        e.total = order.total().amount();
        if (e.createdAt == null) e.createdAt = order.createdAt();
        syncLines(e, order.lines());

        JpaOrderEntity saved = repo.save(e);
        order.assignId(saved.id);
        return order;
    }

    private void syncLines(JpaOrderEntity e, List<OrderLine> domainLines) {
        if (e.lines.size() != domainLines.size()) {
            e.lines.clear();
            for (OrderLine l : domainLines) e.lines.add(toJpaLine(l));
            return;
        }
        for (int i = 0; i < domainLines.size(); i++) {          // update in place (preserve ids)
            JpaOrderLine je = e.lines.get(i);
            OrderLine dl = domainLines.get(i);
            je.sku = dl.sku();
            je.quantity = dl.quantity();
            je.unitPrice = dl.unitPrice().amount();
            je.discountRate = dl.volumeDiscountRate().value();
            je.lineSubtotal = dl.lineSubtotal().amount();
            je.reservationId = dl.reservationId();
        }
    }

    private JpaOrderLine toJpaLine(OrderLine l) {
        JpaOrderLine je = new JpaOrderLine();
        je.sku = l.sku();
        je.quantity = l.quantity();
        je.unitPrice = l.unitPrice().amount();
        je.discountRate = l.volumeDiscountRate().value();
        je.lineSubtotal = l.lineSubtotal().amount();
        je.reservationId = l.reservationId();
        return je;
    }

    @Override
    public Optional<Order> findById(long id) { return repo.findById(id).map(this::toDomain); }

    @Override
    public List<Order> findAll() { return repo.findAll().stream().map(this::toDomain).toList(); }

    @Override
    public void delete(Order order) { if (order.id() != null) repo.deleteById(order.id()); }

    private Order toDomain(JpaOrderEntity e) {
        List<OrderLine> lines = e.lines.stream().map(l -> OrderLine.rehydrate(
                l.sku, l.quantity, new Money(l.unitPrice), new Rate(l.discountRate),
                new Money(l.lineSubtotal), l.reservationId)).toList();
        return Order.rehydrate(e.id, new CustomerId(e.customerId), OrderStatus.valueOf(e.status), lines,
                new Money(e.subtotal), new Money(nz(e.discount)), new Money(nz(e.tax)),
                new Money(nz(e.shipping)), new Money(e.total), e.createdAt);
    }

    private static BigDecimal nz(BigDecimal v) { return v == null ? BigDecimal.ZERO : v; }
}
