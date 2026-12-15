package com.erp.llmgateway.infrastructure.config;

import com.erp.llmgateway.application.AssistService;
import com.erp.llmgateway.domain.model.FailureMode;
import com.erp.llmgateway.domain.port.AssistQueue;
import com.erp.llmgateway.domain.port.EscalationRecorder;
import com.erp.llmgateway.domain.port.PendingResults;
import com.erp.llmgateway.domain.port.PerceptionPort;
import com.erp.llmgateway.domain.port.RagPort;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.client.ClientHttpRequestFactories;
import org.springframework.boot.web.client.ClientHttpRequestFactorySettings;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestClient;

import java.time.Duration;

/** Composition root — the RAG and perception clients, the failure-mode policy, and the assist service. */
@Configuration
public class GatewayConfig {

    @Bean
    RestClient ragClient(@Value("${ai.rag-url}") String url,
                         @Value("${ai.request-timeout-ms}") long timeoutMs) {
        var settings = ClientHttpRequestFactorySettings.DEFAULTS
                .withConnectTimeout(Duration.ofSeconds(2))
                .withReadTimeout(Duration.ofMillis(timeoutMs));
        return RestClient.builder()
                .baseUrl(url)
                .requestFactory(ClientHttpRequestFactories.get(settings))
                .build();
    }

    /** The small multimodal model (Classes C2/C3). Same timeout knob as the RAG tier. */
    @Bean
    RestClient perceptionClient(@Value("${ai.perception-url}") String url,
                                @Value("${ai.request-timeout-ms}") long timeoutMs) {
        var settings = ClientHttpRequestFactorySettings.DEFAULTS
                .withConnectTimeout(Duration.ofSeconds(2))
                .withReadTimeout(Duration.ofMillis(timeoutMs));
        return RestClient.builder()
                .baseUrl(url)
                .requestFactory(ClientHttpRequestFactories.get(settings))
                .build();
    }

    @Bean
    FailureMode failureMode(@Value("${ai.failure-mode}") String mode) { return FailureMode.from(mode); }

    @Bean
    AssistService assistService(RagPort rag, PerceptionPort perception, AssistQueue queue, PendingResults pending,
                                FailureMode failureMode, EscalationRecorder escalations) {
        return new AssistService(rag, perception, queue, pending, failureMode, escalations);
    }
}
