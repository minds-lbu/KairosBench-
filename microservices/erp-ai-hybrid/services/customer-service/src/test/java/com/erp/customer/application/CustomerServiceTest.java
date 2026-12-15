package com.erp.customer.application;

import com.erp.customer.domain.model.*;
import com.erp.customer.domain.port.Customers;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.*;

import static org.assertj.core.api.Assertions.*;

/** Outside-in test of the customer credit use cases against an in-memory fake. */
class CustomerServiceTest {

    private FakeCustomers repo;
    private CustomerService svc;
    private long id;

    @BeforeEach
    void setUp() {
        repo = new FakeCustomers();
        svc = new CustomerService(repo);
        id = svc.register("Ada", "ada@x.io", Tier.SILVER, Money.of("500.00")).id();
    }

    @Test
    void chargeReducesAvailableCredit() {
        Customer c = svc.charge(id, Money.of("200.00"));
        assertThat(c.availableCredit()).isEqualTo(Money.of("300.00"));
    }

    @Test
    void chargeBeyondCreditThrows402Equivalent() {
        assertThatThrownBy(() -> svc.charge(id, Money.of("600.00"))).isInstanceOf(InsufficientCredit.class);
    }

    @Test
    void suspendedCustomerChargeThrows() {
        svc.changeStatus(id, CustomerStatus.SUSPENDED);
        assertThatThrownBy(() -> svc.charge(id, Money.of("10.00"))).isInstanceOf(CustomerSuspended.class);
    }

    @Test
    void releaseRestoresCredit() {
        svc.charge(id, Money.of("200.00"));
        svc.release(id, Money.of("200.00"));
        assertThat(svc.get(id).availableCredit()).isEqualTo(Money.of("500.00"));
    }

    @Test
    void creditCheckDoesNotMutate() {
        var decision = svc.creditCheck(id, Money.of("500.00"));
        assertThat(decision.approved()).isTrue();
        assertThat(svc.get(id).availableCredit()).isEqualTo(Money.of("500.00"));
    }

    @Test
    void unknownCustomerIs404() {
        assertThatThrownBy(() -> svc.get(999)).isInstanceOf(CustomerNotFound.class);
    }

    static class FakeCustomers implements Customers {
        final Map<Long, Customer> store = new LinkedHashMap<>();
        long seq = 0;
        public Customer save(Customer c) {
            if (c.id() == null) c.assignId(++seq);
            store.put(c.id(), c);
            return c;
        }
        public Optional<Customer> findById(long id) { return Optional.ofNullable(store.get(id)); }
        public Optional<Customer> findForUpdate(long id) { return findById(id); }
        public List<Customer> findAll() { return new ArrayList<>(store.values()); }
    }
}
