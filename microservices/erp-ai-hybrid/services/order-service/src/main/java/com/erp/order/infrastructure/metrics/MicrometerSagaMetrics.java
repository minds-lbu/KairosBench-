package com.erp.order.infrastructure.metrics;

import com.erp.order.domain.port.SagaMetrics;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;

import java.util.EnumMap;
import java.util.Map;

/**
 * Micrometer binding for {@link SagaMetrics}.
 *
 * <p>Emits, under the Prometheus registry already configured for this service:
 * <ul>
 *   <li>{@code erp_saga_started_total}</li>
 *   <li>{@code erp_saga_committed_total}</li>
 *   <li>{@code erp_saga_compensated_total{step="reserve_stock"|"charge_credit"}}</li>
 * </ul>
 *
 * <p>The names are fixed by the {@code transactional} indicator profile, which
 * computes the compensation rate as
 * {@code rate(erp_saga_compensated_total) / rate(erp_saga_started_total)}.
 * Micrometer appends {@code _total} to a counter when it renders in the
 * Prometheus exposition format, so the meter names here deliberately omit it.
 *
 * <p>Every counter is registered eagerly in the constructor, including each
 * value of the {@code step} label. An unregistered counter is absent from the
 * scrape rather than zero, and {@code rate()} over an absent series yields no
 * samples at all — so a run with no compensations would produce an empty
 * result instead of the zero that a healthy baseline needs to report.
 */
public class MicrometerSagaMetrics implements SagaMetrics {

    private final Counter started;
    private final Counter committed;
    private final Map<Step, Counter> compensated = new EnumMap<>(Step.class);

    public MicrometerSagaMetrics(MeterRegistry registry) {
        this.started = Counter.builder("erp_saga_started")
                .description("Place-order sagas begun.")
                .register(registry);
        this.committed = Counter.builder("erp_saga_committed")
                .description("Place-order sagas that reached a committed terminal state.")
                .register(registry);
        for (Step step : Step.values()) {
            compensated.put(step, Counter.builder("erp_saga_compensated")
                    .description("Place-order sagas that rolled back through the compensating path.")
                    .tag("step", step.label())
                    .register(registry));
        }
    }

    @Override public void started() { started.increment(); }

    @Override public void committed() { committed.increment(); }

    @Override public void compensated(Step reason) { compensated.get(reason).increment(); }
}
