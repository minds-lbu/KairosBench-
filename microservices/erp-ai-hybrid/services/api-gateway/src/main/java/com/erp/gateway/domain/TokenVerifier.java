package com.erp.gateway.domain;

/**
 * Outbound port for stateless token verification. The gateway only verifies
 * (auth-service issues); a JJWT adapter implements it in infrastructure.
 */
public interface TokenVerifier {

    /** Verified identity carried by a token; {@link #invalid()} for bad/expired ones. */
    record Identity(boolean valid, String subject, String roles) {
        public static Identity invalid() { return new Identity(false, null, null); }
    }

    Identity verify(String token);
}
