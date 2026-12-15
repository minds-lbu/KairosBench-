package com.erp.auth.domain.model;

/** Domain exceptions for authentication. */
public final class AuthExceptions {
    private AuthExceptions() {}

    /** Wrong username/password (→401). */
    public static class BadCredentials extends RuntimeException {
        public BadCredentials() { super("bad credentials"); }
    }

    /** Registration with an existing username (→409). */
    public static class UsernameTaken extends RuntimeException {
        public UsernameTaken(String username) { super("username taken: " + username); }
    }
}
