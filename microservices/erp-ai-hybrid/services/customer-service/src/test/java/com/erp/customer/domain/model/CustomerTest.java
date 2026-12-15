package com.erp.customer.domain.model;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.*;

class CustomerTest {

    private Customer active(String limit) {
        return Customer.register("Ada", "ada@x.io", Tier.GOLD, Money.of(limit));
    }

    @Test
    void availableCreditIsLimitMinusOutstanding() {
        Customer c = active("1000.00");
        c.charge(Money.of("300.00"));
        assertThat(c.availableCredit()).isEqualTo(Money.of("700.00"));
    }

    @Test
    void chargeBeyondAvailableIsRejectedAndLeavesBalanceUnchanged() {
        Customer c = active("100.00");
        assertThatThrownBy(() -> c.charge(Money.of("150.00"))).isInstanceOf(InsufficientCredit.class);
        assertThat(c.availableCredit()).isEqualTo(Money.of("100.00"));
    }

    @Test
    void suspendedCustomerCannotBeCharged() {
        Customer c = active("1000.00");
        c.changeStatus(CustomerStatus.SUSPENDED);
        assertThatThrownBy(() -> c.charge(Money.of("10.00"))).isInstanceOf(CustomerSuspended.class);
    }

    @Test
    void releaseFloorsOutstandingAtZero() {
        Customer c = active("1000.00");
        c.charge(Money.of("50.00"));
        c.release(Money.of("80.00"));                 // more than outstanding
        assertThat(c.availableCredit()).isEqualTo(Money.of("1000.00"));
    }

    @Test
    void assessReflectsTierAndBalanceWithoutMutating() {
        Customer c = active("100.00");
        var ok = c.assess(Money.of("100.00"));
        assertThat(ok.approved()).isTrue();
        assertThat(ok.discountRate()).isEqualByComparingTo("0.10");   // GOLD

        var tooMuch = c.assess(Money.of("100.01"));
        assertThat(tooMuch.approved()).isFalse();
        assertThat(tooMuch.reason()).isEqualTo("insufficient_credit");
        assertThat(c.availableCredit()).isEqualTo(Money.of("100.00")); // unchanged
    }

    @Test
    void suspendedAssessmentReportsSuspended() {
        Customer c = active("100.00");
        c.changeStatus(CustomerStatus.SUSPENDED);
        assertThat(c.assess(Money.of("1.00")).reason()).isEqualTo("customer_suspended");
    }
}
