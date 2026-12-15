package com.erp.gateway.infrastructure;

import com.erp.gateway.domain.TokenVerifier;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.util.Date;

import static org.assertj.core.api.Assertions.assertThat;

/** Verifies the gateway accepts tokens signed with the shared secret and rejects others. */
class JwtTokenVerifierTest {

    private static final String SECRET = "erp-ai-hybrid-dev-secret-change-me-please-0123456789";
    private final JwtTokenVerifier verifier = new JwtTokenVerifier(SECRET);

    private static String sign(String secret, String subject, String roles) {
        return Jwts.builder().subject(subject).claim("roles", roles)
                .issuedAt(new Date()).expiration(new Date(System.currentTimeMillis() + 60_000))
                .signWith(Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8))).compact();
    }

    @Test
    void acceptsTokenSignedWithSharedSecret() {
        TokenVerifier.Identity id = verifier.verify(sign(SECRET, "ada", "ADMIN"));
        assertThat(id.valid()).isTrue();
        assertThat(id.subject()).isEqualTo("ada");
        assertThat(id.roles()).isEqualTo("ADMIN");
    }

    @Test
    void rejectsTokenSignedWithAnotherSecret() {
        String foreign = sign("a-totally-different-secret-key-9876543210zzzzz", "ada", "ADMIN");
        assertThat(verifier.verify(foreign).valid()).isFalse();
    }

    @Test
    void rejectsGarbage() {
        assertThat(verifier.verify("not-a-jwt").valid()).isFalse();
    }
}
