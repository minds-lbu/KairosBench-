package com.erp.auth.domain.model;

/**
 * UserAccount aggregate root — a login identity with a BCrypt password hash and
 * comma-separated roles. The aggregate holds only the hash (never the raw
 * password); hashing/verification is delegated to the {@code PasswordHasher}
 * port so the domain stays free of the crypto library.
 */
public class UserAccount {

    private Long id;
    private final Username username;
    private final String passwordHash;
    private final String roles;

    private UserAccount(Long id, Username username, String passwordHash, String roles) {
        this.id = id;
        this.username = username;
        this.passwordHash = passwordHash;
        this.roles = roles == null || roles.isBlank() ? "USER" : roles;
    }

    public static UserAccount register(Username username, String passwordHash, String roles) {
        if (passwordHash == null || passwordHash.isBlank())
            throw new IllegalArgumentException("password hash required");
        return new UserAccount(null, username, passwordHash, roles);
    }

    public static UserAccount rehydrate(Long id, Username username, String passwordHash, String roles) {
        return new UserAccount(id, username, passwordHash, roles);
    }

    public void assignId(Long id) { this.id = id; }

    public Long id() { return id; }
    public Username username() { return username; }
    public String passwordHash() { return passwordHash; }
    public String roles() { return roles; }
}
