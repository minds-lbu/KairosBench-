package com.erp.auth.application;

import com.erp.auth.domain.model.AuthExceptions.BadCredentials;
import com.erp.auth.domain.model.AuthExceptions.UsernameTaken;
import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.model.Username;
import com.erp.auth.domain.port.PasswordHasher;
import com.erp.auth.domain.port.TokenIssuer;
import com.erp.auth.domain.port.Users;

/**
 * Application service for authentication use cases (framework-light). It wires
 * the {@link UserAccount} aggregate to the password-hashing and token-issuing
 * ports; it holds no crypto/JWT code of its own.
 */
public class AuthService {

    private final Users users;
    private final PasswordHasher hasher;
    private final TokenIssuer tokens;

    public AuthService(Users users, PasswordHasher hasher, TokenIssuer tokens) {
        this.users = users;
        this.hasher = hasher;
        this.tokens = tokens;
    }

    public record LoginResult(String token, String tokenType, String roles) {}

    public UserAccount register(String username, String rawPassword, String roles) {
        Username name = new Username(username);
        if (users.findByUsername(name).isPresent()) throw new UsernameTaken(name.value());
        return users.save(UserAccount.register(name, hasher.hash(rawPassword), roles));
    }

    public UserAccount authenticate(String username, String rawPassword) {
        UserAccount u = users.findByUsername(new Username(username)).orElseThrow(BadCredentials::new);
        if (!hasher.matches(rawPassword, u.passwordHash())) throw new BadCredentials();
        return u;
    }

    public LoginResult login(String username, String rawPassword) {
        UserAccount u = authenticate(username, rawPassword);
        return new LoginResult(tokens.issue(u.username().value(), u.roles()), "Bearer", u.roles());
    }

    public TokenIssuer.Verification validate(String token) { return tokens.verify(token); }

    /** Idempotently create the seed operator account (startup). */
    public void ensureSeedUser(String username, String rawPassword, String roles) {
        if (users.findByUsername(new Username(username)).isEmpty()) {
            users.save(UserAccount.register(new Username(username), hasher.hash(rawPassword), roles));
        }
    }
}
