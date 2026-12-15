package com.erp.gateway.infrastructure;

import com.erp.gateway.domain.TokenVerifier;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;

/**
 * HS256 JWT adapter for the {@link TokenVerifier} port. The secret must match
 * auth-service's; any verification error yields an invalid identity (never throws).
 */
@Component
public class JwtTokenVerifier implements TokenVerifier {

    private final SecretKey key;

    public JwtTokenVerifier(@Value("${gateway.auth.jwt-secret}") String secret) {
        this.key = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
    }

    @Override public Identity verify(String token) {
        try {
            var claims = Jwts.parser().verifyWith(key).build().parseSignedClaims(token).getPayload();
            return new Identity(true, String.valueOf(claims.getSubject()), String.valueOf(claims.get("roles")));
        } catch (Exception e) {
            return Identity.invalid();
        }
    }
}
