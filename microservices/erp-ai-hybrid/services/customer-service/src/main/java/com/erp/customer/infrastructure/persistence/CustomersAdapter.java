package com.erp.customer.infrastructure.persistence;

import com.erp.customer.domain.model.CreditLine;
import com.erp.customer.domain.model.Customer;
import com.erp.customer.domain.model.Money;
import com.erp.customer.domain.port.Customers;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public class CustomersAdapter implements Customers {

    private final CustomerJpaRepo repo;

    CustomersAdapter(CustomerJpaRepo repo) { this.repo = repo; }

    @Override public Customer save(Customer c) {
        JpaCustomer e = c.id() == null ? new JpaCustomer()
                : repo.findById(c.id()).orElseGet(JpaCustomer::new);
        e.name = c.name();
        e.email = c.email();
        e.tier = c.tier();
        e.status = c.status();
        e.creditLimit = c.creditLine().limit().amount();
        e.outstanding = c.creditLine().outstanding().amount();
        JpaCustomer saved = repo.save(e);
        c.assignId(saved.id);
        return c;
    }

    @Override public Optional<Customer> findById(long id) { return repo.findById(id).map(this::toDomain); }

    @Override public Optional<Customer> findForUpdate(long id) { return repo.findWithLockById(id).map(this::toDomain); }

    @Override public List<Customer> findAll() { return repo.findAll().stream().map(this::toDomain).toList(); }

    private Customer toDomain(JpaCustomer e) {
        return Customer.rehydrate(e.id, e.name, e.email, e.tier, e.status,
                new CreditLine(new Money(e.creditLimit), new Money(e.outstanding)));
    }
}
