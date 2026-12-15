package com.erp.gateway.domain;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class AccessPolicyTest {

    private static final List<String> OPEN = List.of("/api/auth/", "/actuator/");

    @Test
    void openPrefixesAreNeverProtected() {
        AccessPolicy p = new AccessPolicy(true, OPEN);
        assertThat(p.isProtected("/api/auth/login")).isFalse();
        assertThat(p.isProtected("/actuator/health")).isFalse();
    }

    @Test
    void otherPathsAreProtectedWhenEnabled() {
        AccessPolicy p = new AccessPolicy(true, OPEN);
        assertThat(p.isProtected("/api/orders")).isTrue();
        assertThat(p.isProtected("/api/v1/assist")).isTrue();
    }

    @Test
    void nothingIsProtectedWhenDisabled() {
        AccessPolicy p = new AccessPolicy(false, OPEN);
        assertThat(p.isProtected("/api/orders")).isFalse();
    }
}
