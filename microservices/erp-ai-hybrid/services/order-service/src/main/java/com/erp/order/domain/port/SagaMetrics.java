package com.erp.order.domain.port;

/**
 * Outbound port for the place-order saga's outcome counters.
 *
 * <p>These exist because of what a compensating saga does to conventional
 * indicators: the rollback completes, the API boundary returns success, and
 * both latency and error-rate SLIs stay green while the business outcome
 * silently failed. Detecting that requires counting compensations, not
 * measuring time. The counters are consumed by the {@code transactional}
 * indicator profile.
 *
 * <p>The port keeps {@link com.erp.order.application.OrderApplicationService}
 * framework-light and unit-testable with plain fakes; the Micrometer binding
 * lives in the infrastructure layer. {@link #NONE} is the null object for
 * tests and for any wiring that does not care about metrics.
 */
public interface SagaMetrics {

    /** A saga has begun. Incremented once per {@code place} call, before any I/O. */
    void started();

    /** A saga reached a terminal committed state. */
    void committed();

    /**
     * A saga entered its compensating path and rolled back.
     *
     * @param reason short, low-cardinality label for the failing step
     *               (see {@link Step}) — never free text, since it becomes a
     *               Prometheus label value.
     */
    void compensated(Step reason);

    /** The saga step whose failure triggered compensation. */
    enum Step {
        /** Stock could not be held for one of the lines. */
        RESERVE_STOCK,
        /** Stock was held but the credit charge failed. */
        CHARGE_CREDIT;

        public String label() {
            return name().toLowerCase(java.util.Locale.ROOT);
        }
    }

    /** No-op implementation. */
    SagaMetrics NONE = new SagaMetrics() {
        @Override public void started() {}
        @Override public void committed() {}
        @Override public void compensated(Step reason) {}
    };
}
