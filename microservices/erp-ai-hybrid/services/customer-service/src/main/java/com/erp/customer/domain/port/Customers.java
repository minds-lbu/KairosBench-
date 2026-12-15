package com.erp.customer.domain.port;

import com.erp.customer.domain.model.Customer;

import java.util.List;
import java.util.Optional;

/**
 * Outbound port for {@link Customer} persistence. {@link #findForUpdate} takes a
 * pessimistic lock so concurrent charges/releases serialise on the credit line.
 */
public interface Customers {
    Customer save(Customer customer);
    Optional<Customer> findById(long id);
    Optional<Customer> findForUpdate(long id);
    List<Customer> findAll();
}
