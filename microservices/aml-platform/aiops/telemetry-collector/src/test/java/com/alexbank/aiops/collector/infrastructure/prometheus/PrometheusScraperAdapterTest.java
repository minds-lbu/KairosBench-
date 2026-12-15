package com.alexbank.aiops.collector.infrastructure.prometheus;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Every metric family must reach the pipeline as one stationary value per
 * service: counters as a per-service rate, never as a raw cumulative total.
 */
class PrometheusScraperAdapterTest {

    @Test
    void countersAreQueriedAsPerServiceRates() {
        for (PrometheusScraperAdapter.MetricSpec spec : PrometheusScraperAdapter.METRICS) {
            String q = PrometheusScraperAdapter.promQuery(spec, "a|b");
            assertTrue(q.startsWith("sum by (job) (") || q.startsWith("avg by (job) ("),
                    "not reduced per service: " + q);
            boolean cumulative = spec.metric().endsWith("_total") || spec.metric().endsWith("_count")
                    || spec.metric().endsWith("_seconds_sum");
            if (cumulative) {
                assertTrue(q.contains("rate(" + spec.metric()), "counter not rated: " + q);
                assertEquals(spec.metric() + "_rate", spec.publishedName());
            }
        }
    }

    @Test
    void counterQueryShape() {
        var spec = new PrometheusScraperAdapter.MetricSpec(
                "aml_alerts_raised_total", PrometheusScraperAdapter.Kind.COUNTER);
        assertEquals("sum by (job) (rate(aml_alerts_raised_total{job=~\"a|b\"}[1m]))",
                PrometheusScraperAdapter.promQuery(spec, "a|b"));
    }
}
