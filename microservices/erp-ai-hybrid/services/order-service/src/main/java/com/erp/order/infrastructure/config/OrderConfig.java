package com.erp.order.infrastructure.config;

import com.erp.order.application.OrderApplicationService;
import com.erp.order.domain.model.Money;
import com.erp.order.domain.model.ShippingPolicy;
import com.erp.order.domain.port.*;
import com.erp.order.infrastructure.client.*;
import com.erp.order.infrastructure.metrics.MicrometerSagaMetrics;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestClient;

import java.math.BigDecimal;

/**
 * Composition root — wires the outbound adapters, the shipping policy, and the
 * framework-light {@link OrderApplicationService}. The RestClient base URLs and
 * shipping config come from env-overridable {@code application.yml} keys.
 */
@Configuration
public class OrderConfig {

    @Bean CustomerPort customerPort(@Value("${erp.customer-url}") String url) {
        return new CustomerRestAdapter(RestClient.create(url));
    }

    @Bean ProductCatalogPort productCatalogPort(@Value("${erp.product-url}") String url) {
        return new ProductRestAdapter(RestClient.create(url));
    }

    @Bean StockPort stockPort(@Value("${erp.inventory-url}") String url) {
        return new StockRestAdapter(RestClient.create(url));
    }

    @Bean OrderInfoExtractionPort extractionPort(@Value("${erp.llm-gateway-url}") String url) {
        return new LlmGatewayExtractionAdapter(RestClient.create(url));
    }

    @Bean ShippingPolicy shippingPolicy(@Value("${erp.free-shipping-threshold}") BigDecimal threshold,
                                        @Value("${erp.shipping-fee}") BigDecimal fee) {
        return new ShippingPolicy(new Money(threshold), new Money(fee));
    }

    @Bean SagaMetrics sagaMetrics(MeterRegistry registry) {
        return new MicrometerSagaMetrics(registry);
    }

    @Bean OrderApplicationService orderApplicationService(
            OrderRepository orders, CustomerPort customers, ProductCatalogPort catalog,
            StockPort stock, OrderInfoExtractionPort extraction, ShippingPolicy shippingPolicy,
            SagaMetrics sagaMetrics) {
        return new OrderApplicationService(orders, customers, catalog, stock, extraction,
                                           shippingPolicy, sagaMetrics);
    }
}
