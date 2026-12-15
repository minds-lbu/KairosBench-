package com.alexbank.aiops.collector.infrastructure.prometheus;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.alexbank.aiops.collector.domain.MetricSignal;
import com.alexbank.aiops.collector.infrastructure.kafka.SignalPublisher;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.util.UriComponentsBuilder;

import java.net.URI;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

@Slf4j
@Component
@RequiredArgsConstructor
public class PrometheusScraperAdapter {

    /**
     * How a metric family is reduced to one value per service per poll.
     *
     * Counters used to be published as their raw cumulative values, one signal
     * per pod and label set. A cumulative counter only grows, so every new window
     * sat above its own baseline and the detector flagged ~48% of windows
     * (measured 2026-11-05); any two growing counters also correlate near 1, which
     * swamped the root-cause ranking; and with three replicas a window mixed three
     * pods' totals, so its first-to-last change was meaningless. Counters are now
     * published as a per-service rate and gauges as a per-service aggregate, so
     * each stream is one stationary quantity over time.
     */
    enum Kind { COUNTER, GAUGE_SUM, GAUGE_AVG }

    record MetricSpec(String metric, Kind kind) {
        /** Name the reduced series is published under. A rate is not the counter. */
        String publishedName() {
            return kind == Kind.COUNTER ? metric + "_rate" : metric;
        }
    }

    static final List<MetricSpec> METRICS = List.of(
            new MetricSpec("http_server_requests_seconds_count", Kind.COUNTER),
            new MetricSpec("http_server_requests_seconds_sum",   Kind.COUNTER),
            new MetricSpec("jvm_memory_used_bytes",              Kind.GAUGE_SUM),
            new MetricSpec("process_cpu_usage",                  Kind.GAUGE_AVG), // JVM gauge 0-1
            new MetricSpec("aml_alerts_raised_total",            Kind.COUNTER),
            new MetricSpec("aml_outbox_dispatched_total",        Kind.COUNTER)
    );

    /** PromQL giving one value per service (job) for this metric family. */
    static String promQuery(MetricSpec spec, String serviceRegex) {
        String sel = spec.metric() + "{job=~\"" + serviceRegex + "\"}";
        return switch (spec.kind()) {
            case COUNTER   -> "sum by (job) (rate(" + sel + "[1m]))";
            case GAUGE_SUM -> "sum by (job) (" + sel + ")";
            case GAUGE_AVG -> "avg by (job) (" + sel + ")";
        };
    }

    private static final List<String> SERVICES = List.of(
            // AML services
            "customer-kyc",
            "transaction-monitoring",
            "case-management",
            // AIOps services
            "telemetry-collector",
            "stream-processor",
            "decision-engine",
            "remediation-engine",
            "alerting-service",
            "feedback-service",
            "ml-engine",
            "llm-engine"
    );

    @Value("${aiops.collector.prometheus.url:http://localhost:9090}")
    private String prometheusUrl;

    private final RestClient restClient = RestClient.create();
    private final SignalPublisher signalPublisher;
    private final ObjectMapper objectMapper = new ObjectMapper();

    @Scheduled(fixedDelayString = "${aiops.collector.prometheus.interval-ms:30000}")
    public void scrape() {
        log.debug("Starting Prometheus scrape cycle");
        for (MetricSpec spec : METRICS) {
            try {
                List<MetricSignal> signals = queryMetric(spec);
                signals.forEach(signalPublisher::publishMetric);
                log.debug("Scraped {} signals for metric={}", signals.size(), spec.publishedName());
            } catch (Exception e) {
                log.warn("Failed to scrape metric={}: {}", spec.publishedName(), e.getMessage());
            }
        }
    }

    private List<MetricSignal> queryMetric(MetricSpec spec) {
        String metricName = spec.publishedName();
        List<MetricSignal> signals = new ArrayList<>();
        try {
            String serviceRegex = SERVICES.stream().collect(Collectors.joining("|"));
            String promQuery    = promQuery(spec, serviceRegex);

            URI uri = UriComponentsBuilder.fromHttpUrl(prometheusUrl + "/api/v1/query")
                    .queryParam("query", promQuery)
                    .build()
                    .encode()
                    .toUri();

            String response = restClient.get()
                    .uri(uri)
                    .retrieve()
                    .body(String.class);

            if (response == null) {
                return signals;
            }

            JsonNode root = objectMapper.readTree(response);
            JsonNode results = root.path("data").path("result");

            if (results.isArray()) {
                for (JsonNode result : results) {
                    JsonNode metricNode = result.path("metric");
                    JsonNode valueNode  = result.path("value");

                    Map<String, String> labels = new HashMap<>();
                    metricNode.fields().forEachRemaining(entry -> labels.put(entry.getKey(), entry.getValue().asText()));

                    String service = labels.getOrDefault("job",
                            labels.getOrDefault("service", "unknown"));

                    double value = 0.0;
                    if (valueNode.isArray() && valueNode.size() > 1) {
                        value = Double.parseDouble(valueNode.get(1).asText());
                    }
                    if (!Double.isFinite(value)) {
                        continue; // e.g. avg over no samples; a NaN feature poisons the window
                    }

                    signals.add(new MetricSignal(service, Instant.now(), metricName, value, labels));
                }
            }
        } catch (RestClientException e) {
            log.warn("HTTP error querying Prometheus for metric={}: {}", metricName, e.getMessage());
        } catch (Exception e) {
            log.error("Unexpected error querying Prometheus for metric={}: {}", metricName, e.getMessage(), e);
        }
        return signals;
    }
}
