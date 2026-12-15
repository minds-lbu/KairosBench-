package com.erp.customer.domain.model;

/**
 * Customer aggregate root — account identity, membership tier, status, and an
 * embedded {@link CreditLine} value object. All credit rules live here: only an
 * ACTIVE customer can be charged, and charges must fit inside available credit.
 * The application service takes a pessimistic lock before charge/release.
 */
public class Customer {

    private Long id;
    private String name;
    private String email;
    private Tier tier;
    private CustomerStatus status;
    private CreditLine creditLine;

    private Customer(Long id, String name, String email, Tier tier, CustomerStatus status, CreditLine creditLine) {
        this.id = id;
        this.name = name;
        this.email = email;
        this.tier = tier;
        this.status = status;
        this.creditLine = creditLine;
    }

    public static Customer register(String name, String email, Tier tier, Money creditLimit) {
        return new Customer(null, name == null ? "unknown" : name, email == null ? "" : email,
                tier == null ? Tier.STANDARD : tier, CustomerStatus.ACTIVE, CreditLine.of(creditLimit));
    }

    public static Customer rehydrate(Long id, String name, String email, Tier tier,
                                     CustomerStatus status, CreditLine creditLine) {
        return new Customer(id, name, email, tier, status, creditLine);
    }

    public boolean isActive() { return status == CustomerStatus.ACTIVE; }

    /** Non-mutating credit decision used by order pricing before reservation. */
    public CreditDecision assess(Money amount) {
        if (!isActive()) return new CreditDecision(false, creditLine.available(), tier.discountRate(), "customer_suspended");
        boolean ok = creditLine.canAfford(amount);
        return new CreditDecision(ok, creditLine.available(), tier.discountRate(),
                ok ? "ok" : "insufficient_credit");
    }

    public record CreditDecision(boolean approved, Money availableCredit,
                                 java.math.BigDecimal discountRate, String reason) {}

    /** Reserve credit on order confirmation. */
    public void charge(Money amount) {
        if (!isActive()) throw new CustomerSuspended();
        creditLine = creditLine.charge(amount);           // throws InsufficientCredit if short
    }

    /** Release credit on cancellation/refund. */
    public void release(Money amount) {
        creditLine = creditLine.release(amount);
    }

    public void changeStatus(CustomerStatus status) { this.status = status; }

    public void assignId(Long id) { this.id = id; }

    public Long id() { return id; }
    public String name() { return name; }
    public String email() { return email; }
    public Tier tier() { return tier; }
    public CustomerStatus status() { return status; }
    public CreditLine creditLine() { return creditLine; }
    public Money availableCredit() { return creditLine.available(); }
}
