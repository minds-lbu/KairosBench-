package com.erp.auth.domain.port;

/**
 * Outbound port for signed token issuance/verification (HS256 JWT adapter in
 * infrastructure). The domain deals in subjects/roles, not JWT internals.
 */
public interface TokenIssuer {

    String issue(String subject, String roles);

    /** Parsed, verified claims. */
    record Verification(boolean valid, String subject, String roles, String expiresAt, String reason) {
        public static Verification invalid(String reason) { return new Verification(false, null, null, null, reason); }
    }

    /** Verify a token; returns an invalid Verification (never throws) for bad/expired tokens. */
    Verification verify(String token);
}
