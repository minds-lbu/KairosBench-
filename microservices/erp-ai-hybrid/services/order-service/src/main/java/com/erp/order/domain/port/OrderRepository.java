package com.erp.order.domain.port;

import com.erp.order.domain.model.Order;

import java.util.List;
import java.util.Optional;

/**
 * Outbound port: persistence of the {@link Order} aggregate. Declared in the
 * domain; implemented by an infrastructure adapter over Spring Data JPA. The
 * domain never sees JPA.
 */
public interface OrderRepository {
    Order save(Order order);
    Optional<Order> findById(long id);
    List<Order> findAll();
    void delete(Order order);
}
