package com.alexbank.aml.casemanagement.infrastructure.api;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;

import java.util.Optional;

/**
 * HTTP client to the Customer / KYC service.
 *
 * Used when an investigator opens or works a case — we want to surface
 * the customer's legal name and risk indicators alongside the case
 * record.
 *
 * Contract is locked by Pact — see CustomerLookupConsumerPactTest.
 */
@Component
public class KycClient {

    private final RestClient restClient;

    // RestClient.Builder is injected, not created with the static
    // RestClient.builder(). Only the auto-configured builder bean carries Spring
    // Boot's ObservationRestClientCustomizer, which is what writes the
    // `traceparent` header on the outgoing request. Built statically, the call
    // is untraced: Tempo sees the callee's span as a new trace root, the service
    // graph shows `user -> customer-kyc` instead of an edge from this service,
    // and any analysis that needs call direction -- the evaluation's cascade
    // reachability restriction -- has no graph to work with. Confirmed on
    // 2026-08-26: three edges in the service graph, all of them `user -> *`.
    public KycClient(RestClient.Builder builder,
                     @Value("${aml.kyc.base-url:http://localhost:8082}") String baseUrl) {
        this.restClient = builder
                .baseUrl(baseUrl)
                .build();
    }

    public Optional<CustomerProfile> findById(String customerId) {
        try {
            return Optional.ofNullable(restClient.get()
                    .uri("/api/v1/customers/{id}", customerId)
                    .retrieve()
                    .body(CustomerProfile.class));
        } catch (HttpClientErrorException.NotFound e) {
            return Optional.empty();
        }
    }
}
