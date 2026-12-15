package com.erp.customer.domain.model;

/**
 * CreditLine value object — an immutable (limit, outstanding) pair. Charging and
 * releasing return a new instance; charging beyond the available balance is
 * rejected. Equality is by value.
 */
public record CreditLine(Money limit, Money outstanding) {

    public CreditLine {
        if (limit == null || outstanding == null) throw new IllegalArgumentException("credit line requires amounts");
    }

    public static CreditLine of(Money limit) { return new CreditLine(limit, Money.ZERO); }

    public Money available() {
        // limit - outstanding, floored at zero (outstanding never exceeds limit here)
        return limit.minusFloored(outstanding);
    }

    /** Reserve credit; throws {@link InsufficientCredit} if the balance is short. */
    public CreditLine charge(Money amount) {
        if (available().isLessThan(amount)) throw new InsufficientCredit();
        return new CreditLine(limit, outstanding.plus(amount));
    }

    /** Release credit; outstanding is floored at zero. */
    public CreditLine release(Money amount) {
        return new CreditLine(limit, outstanding.minusFloored(amount));
    }

    public boolean canAfford(Money amount) { return !available().isLessThan(amount); }
}
