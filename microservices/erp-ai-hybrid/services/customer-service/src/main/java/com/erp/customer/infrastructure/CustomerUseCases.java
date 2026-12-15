package com.erp.customer.infrastructure;

import com.erp.customer.application.CustomerService;
import com.erp.customer.domain.model.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/** Transactional facade over the framework-light {@link CustomerService}. */
@Service
public class CustomerUseCases {

    private final CustomerService svc;

    public CustomerUseCases(CustomerService svc) { this.svc = svc; }

    @Transactional
    public Customer register(String name, String email, Tier tier, Money creditLimit) {
        return svc.register(name, email, tier, creditLimit);
    }

    @Transactional
    public Customer charge(long id, Money amount) { return svc.charge(id, amount); }

    @Transactional
    public Customer release(long id, Money amount) { return svc.release(id, amount); }

    @Transactional
    public Customer changeStatus(long id, CustomerStatus status) { return svc.changeStatus(id, status); }

    @Transactional(readOnly = true)
    public Customer get(long id) { return svc.get(id); }

    @Transactional(readOnly = true)
    public List<Customer> all() { return svc.all(); }

    @Transactional(readOnly = true)
    public Customer.CreditDecision creditCheck(long id, Money amount) { return svc.creditCheck(id, amount); }
}
