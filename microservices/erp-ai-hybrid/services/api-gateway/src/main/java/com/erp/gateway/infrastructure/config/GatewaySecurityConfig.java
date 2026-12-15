package com.erp.gateway.infrastructure.config;

import com.erp.gateway.domain.AccessPolicy;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.List;

/** Composition root — wires the access policy from env-overridable config. */
@Configuration
public class GatewaySecurityConfig {

    @Bean
    AccessPolicy accessPolicy(@Value("${gateway.auth.enabled:true}") boolean enabled) {
        return new AccessPolicy(enabled, List.of("/api/auth/", "/actuator/"));
    }
}
