package com.erp.auth.infrastructure.security;

import com.erp.auth.domain.port.TokenIssuer;
import io.jsonwebtoken.JwtException;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.util.Date;

/**
 * HS256 JWT adapter for the {@link TokenIssuer} port. The signing secret must
 * match api-gateway's; verification failures are surfaced as an invalid
 * Verification rather than an exception.
 */
@Component
public class JwtTokenIssuer implements TokenIssuer {

    private final SecretKey key;
    private final long ttlSeconds;

    public JwtTokenIssuer(@Value("${auth.jwt-secret}") String secret,
                          @Value("${auth.jwt-ttl-seconds}") long ttlSeconds) {
        this.key = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
        this.ttlSeconds = ttlSeconds;
    }

    @Override public String issue(String subject, String roles) {
        Date now = new Date();
        return Jwts.builder()
                .subject(subject)
                .claim("roles", roles)
                .issuedAt(now)
                .expiration(new Date(now.getTime() + ttlSeconds * 1000))
                .signWith(key)
                .compact();
    }

    @Override public Verification verify(String token) {
        try {
            var c = Jwts.parser().verifyWith(key).build().parseSignedClaims(token).getPayload();
            return new Verification(true, c.getSubject(), String.valueOf(c.get("roles")),
                    c.getExpiration().toInstant().toString(), null);
        } catch (JwtException | IllegalArgumentException e) {
            return Verification.invalid(e.getClass().getSimpleName());
        }
    }
}
