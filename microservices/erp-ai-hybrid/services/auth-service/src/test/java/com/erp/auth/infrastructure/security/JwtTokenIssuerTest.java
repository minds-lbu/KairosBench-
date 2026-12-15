package com.erp.auth.infrastructure.security;

import com.erp.auth.domain.port.TokenIssuer;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/** Unit test of the real JWT adapter: issue → verify round-trip and tamper detection. */
class JwtTokenIssuerTest {

    private final JwtTokenIssuer issuer =
            new JwtTokenIssuer("erp-ai-hybrid-dev-secret-change-me-please-0123456789", 3600);

    @Test
    void issuedTokenVerifies() {
        String token = issuer.issue("ada", "ADMIN");
        TokenIssuer.Verification v = issuer.verify(token);
        assertThat(v.valid()).isTrue();
        assertThat(v.subject()).isEqualTo("ada");
        assertThat(v.roles()).isEqualTo("ADMIN");
    }

    @Test
    void tokenSignedWithAnotherKeyIsInvalid() {
        String token = issuer.issue("ada", "ADMIN");
        JwtTokenIssuer other = new JwtTokenIssuer("a-completely-different-secret-key-0123456789abcdef", 3600);
        assertThat(other.verify(token).valid()).isFalse();     // signature mismatch
    }

    @Test
    void garbageTokenIsInvalidNotThrown() {
        assertThat(issuer.verify("not-a-jwt").valid()).isFalse();
    }
}
