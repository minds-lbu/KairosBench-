package com.erp.customer.application;

import com.erp.customer.domain.model.*;
import com.erp.customer.domain.port.Customers;

import java.util.List;

/** Application service for customer + credit-line use cases (framework-light). */
public class CustomerService {

    private final Customers customers;

    public CustomerService(Customers customers) { this.customers = customers; }

    public Customer register(String name, String email, Tier tier, Money creditLimit) {
        return customers.save(Customer.register(name, email, tier, creditLimit));
    }

    public Customer get(long id) { return require(id); }

    public List<Customer> all() { return customers.findAll(); }

    /** Non-mutating credit decision (read path). */
    public Customer.CreditDecision creditCheck(long id, Money amount) {
        return require(id).assess(amount);
    }

    /** Reserve credit (locked); throws CustomerSuspended (409) / InsufficientCredit (402). */
    public Customer charge(long id, Money amount) {
        Customer c = requireForUpdate(id);
        c.charge(amount);
        return customers.save(c);
    }

    /** Release credit (locked). */
    public Customer release(long id, Money amount) {
        Customer c = requireForUpdate(id);
        c.release(amount);
        return customers.save(c);
    }

    public Customer changeStatus(long id, CustomerStatus status) {
        Customer c = require(id);
        c.changeStatus(status);
        return customers.save(c);
    }

    private Customer require(long id) {
        return customers.findById(id).orElseThrow(() -> new CustomerNotFound(id));
    }

    private Customer requireForUpdate(long id) {
        return customers.findForUpdate(id).orElseThrow(() -> new CustomerNotFound(id));
    }
}
