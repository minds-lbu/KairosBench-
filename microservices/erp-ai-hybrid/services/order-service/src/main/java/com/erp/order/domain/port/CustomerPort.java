package com.erp.order.domain.port;

import com.erp.order.domain.model.CustomerId;
import com.erp.order.domain.model.Money;
import com.erp.order.domain.model.Rate;

/**
 * Outbound port to the customer bounded context (ACL). The adapter translates
 * customer-service JSON into these domain types — raw maps never cross this line.
 */
public interface CustomerPort {

    /** Snapshot needed to price and gate an order. */
    record CustomerAccount(boolean active, Rate tierDiscount) {}

    CustomerAccount fetch(CustomerId customerId);

    /** Charge the order total against the credit line; throws on decline. */
    void chargeCredit(CustomerId customerId, Money amount);

    /** Best-effort refund on cancel/compensation. */
    void releaseCredit(CustomerId customerId, Money amount);
}
