package com.erp.iot.infrastructure.config;

import com.erp.iot.application.DetectDiscrepancy;
import com.erp.iot.application.IngestTelemetry;
import com.erp.iot.application.ResolveDiscrepancy;
import com.erp.iot.domain.model.Calibration;
import com.erp.iot.domain.model.OutagePolicy;
import com.erp.iot.domain.model.RequestClass;
import com.erp.iot.domain.model.ToleranceRule;
import com.erp.iot.domain.port.AiAdvisor;
import com.erp.iot.domain.port.DiscrepancyPublisher;
import com.erp.iot.domain.port.ResolutionPublisher;
import com.erp.iot.domain.port.StockActuator;
import com.erp.iot.domain.port.StockBelief;
import com.erp.iot.domain.port.TelemetryLog;
import com.erp.iot.domain.port.TelemetryPublisher;
import com.erp.iot.infrastructure.client.InventoryStockAdapter;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.client.ClientHttpRequestFactories;
import org.springframework.boot.web.client.ClientHttpRequestFactorySettings;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestClient;

import java.time.Clock;
import java.time.Duration;

/**
 * Composition root. Every experimental knob is a bean built from configuration here —
 * request class, thresholds, calibration, failure mode — so switching C0 to C1 or
 * fail_open to fail_closed is an environment change, never a code change.
 */
@Configuration
public class IotConfig {

    @Bean
    RestClient inventoryClient(@Value("${iot.inventory-url}") String url) {
        var settings = ClientHttpRequestFactorySettings.DEFAULTS
                .withConnectTimeout(Duration.ofSeconds(2))
                .withReadTimeout(Duration.ofSeconds(5));
        return RestClient.builder().baseUrl(url)
                .requestFactory(ClientHttpRequestFactories.get(settings)).build();
    }

    @Bean
    RestClient llmGatewayClient(@Value("${iot.llm-gateway-url}") String url,
                                @Value("${iot.ai-timeout-ms}") long timeoutMs) {
        var settings = ClientHttpRequestFactorySettings.DEFAULTS
                .withConnectTimeout(Duration.ofSeconds(2))
                .withReadTimeout(Duration.ofMillis(timeoutMs));
        return RestClient.builder().baseUrl(url)
                .requestFactory(ClientHttpRequestFactories.get(settings)).build();
    }

    /**
     * The actuation adapter. {@code upsert} (default) overwrites the quantity exactly as
     * before, so every Class-C result already collected stays comparable; {@code document}
     * posts through the Phase-5 ledger and gives {@code FLAG_FOR_COUNT} its real meaning.
     * Switching is an environment change and a re-baseline, never a silent upgrade.
     */
    @Bean
    InventoryStockAdapter inventoryStockAdapter(RestClient inventoryClient,
                                                @Value("${iot.actuation-mode:upsert}") String mode,
                                                RequestClass requestClass) {
        return new InventoryStockAdapter(inventoryClient,
                InventoryStockAdapter.Mode.from(mode), requestClass);
    }

    @Bean
    Clock clock() { return Clock.systemUTC(); }

    @Bean
    Calibration calibration(@Value("${iot.unit-mass-grams}") double unitMass,
                            @Value("${iot.tare-grams}") double tare) {
        return new Calibration(unitMass, tare);
    }

    @Bean
    ToleranceRule toleranceRule(@Value("${iot.tolerance-units}") double tolerance,
                                @Value("${iot.count-threshold-units}") double countThreshold) {
        return new ToleranceRule(tolerance, countThreshold);
    }

    @Bean
    RequestClass requestClass(@Value("${iot.request-class}") String value) {
        return RequestClass.from(value);
    }

    @Bean
    OutagePolicy outagePolicy(@Value("${iot.failure-mode}") String value) {
        return OutagePolicy.from(value);
    }

    @Bean
    IngestTelemetry ingestTelemetry(TelemetryLog log, TelemetryPublisher publisher) {
        return new IngestTelemetry(log, publisher);
    }

    @Bean
    DetectDiscrepancy detectDiscrepancy(StockBelief belief, Calibration calibration,
                                        DiscrepancyPublisher publisher,
                                        @Value("${iot.detection-floor-units}") double floor,
                                        @Value("${iot.history-size}") int historySize,
                                        Clock clock) {
        return new DetectDiscrepancy(belief, calibration, publisher, floor, historySize, clock);
    }

    @Bean
    ResolveDiscrepancy resolveDiscrepancy(ToleranceRule rule, AiAdvisor advisor, StockActuator actuator,
                                          ResolutionPublisher results, RequestClass requestClass,
                                          OutagePolicy outagePolicy) {
        return new ResolveDiscrepancy(rule, advisor, actuator, results, requestClass, outagePolicy);
    }
}
