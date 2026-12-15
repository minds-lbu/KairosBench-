package com.erp.order.infrastructure;

import com.erp.order.application.OrderApplicationService;
import com.erp.order.application.OrderApplicationService.PlaceOrderCommand;
import com.erp.order.domain.model.Order;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * Thin transactional facade over the framework-light
 * {@link OrderApplicationService}. Owning {@code @Transactional} here keeps the
 * application service itself unit-testable with plain fakes while giving each
 * use case a single transaction around the {@code Order} aggregate.
 */
@Service
public class OrderUseCases {

    private final OrderApplicationService svc;

    public OrderUseCases(OrderApplicationService svc) { this.svc = svc; }

    @Transactional
    public Order place(PlaceOrderCommand cmd) { return svc.place(cmd); }

    @Transactional
    public Order advance(long id) { return svc.advance(id); }

    @Transactional
    public Order cancel(long id) { return svc.cancel(id); }

    @Transactional(readOnly = true)
    public Order get(long id) { return svc.get(id); }

    @Transactional(readOnly = true)
    public List<Order> all() { return svc.all(); }

    /** Read + external AI call; the DB read is short and self-contained. */
    @Transactional(readOnly = true)
    public OrderApplicationService.NlLookupResult nlLookup(String query) { return svc.nlLookup(query); }
}
