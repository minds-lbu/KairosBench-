# Order Lifecycle

Orders move through the states: CREATED, CONFIRMED, PICKING, PACKED, SHIPPED, DELIVERED. A CANCELLED state can be entered from CREATED or CONFIRMED only.

An order is CONFIRMED once the customer is validated, stock is reserved, and payment authorization succeeds. Confirmation triggers a warehouse picking task.

Delivery exceptions (failed handoff, damaged parcel) move the order to an EXCEPTION state handled by customer support with a 24-hour SLA.
