package com.erp.auth.application;

import com.erp.auth.domain.model.AuthExceptions.BadCredentials;
import com.erp.auth.domain.model.AuthExceptions.UsernameTaken;
import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.model.Username;
import com.erp.auth.domain.port.PasswordHasher;
import com.erp.auth.domain.port.TokenIssuer;
import com.erp.auth.domain.port.Users;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.*;

import static org.assertj.core.api.Assertions.*;

/** Outside-in test of the auth use cases against in-memory port fakes. */
class AuthServiceTest {

    private FakeUsers users;
    private AuthService svc;

    @BeforeEach
    void setUp() {
        users = new FakeUsers();
        svc = new AuthService(users, new FakeHasher(), new FakeTokens());
    }

    @Test
    void registerThenLoginIssuesToken() {
        svc.register("ada", "s3cret", "ADMIN");
        var result = svc.login("ada", "s3cret");
        assertThat(result.token()).isEqualTo("token:ada:ADMIN");
        assertThat(result.tokenType()).isEqualTo("Bearer");
    }

    @Test
    void duplicateUsernameRejected() {
        svc.register("ada", "s3cret", "USER");
        assertThatThrownBy(() -> svc.register("ada", "other", "USER")).isInstanceOf(UsernameTaken.class);
    }

    @Test
    void wrongPasswordIsBadCredentials() {
        svc.register("ada", "s3cret", "USER");
        assertThatThrownBy(() -> svc.authenticate("ada", "nope")).isInstanceOf(BadCredentials.class);
    }

    @Test
    void unknownUserIsBadCredentials() {
        assertThatThrownBy(() -> svc.authenticate("ghost", "x")).isInstanceOf(BadCredentials.class);
    }

    @Test
    void defaultRoleIsUserWhenBlank() {
        UserAccount u = svc.register("bob", "pw", "");
        assertThat(u.roles()).isEqualTo("USER");
    }

    @Test
    void ensureSeedUserIsIdempotent() {
        svc.ensureSeedUser("admin", "pw", "ADMIN");
        svc.ensureSeedUser("admin", "pw", "ADMIN");
        assertThat(users.store).hasSize(1);
    }

    @Test
    void validateDelegatesToTokenPort() {
        var v = svc.validate("token:ada:ADMIN");
        assertThat(v.valid()).isTrue();
        assertThat(v.subject()).isEqualTo("ada");
    }

    // ---- fakes ----

    static class FakeUsers implements Users {
        final Map<String, UserAccount> store = new LinkedHashMap<>();
        long seq = 0;
        public UserAccount save(UserAccount u) {
            if (u.id() == null) u.assignId(++seq);
            store.put(u.username().value(), u);
            return u;
        }
        public Optional<UserAccount> findByUsername(Username username) {
            return Optional.ofNullable(store.get(username.value()));
        }
    }

    static class FakeHasher implements PasswordHasher {
        public String hash(String raw) { return "H:" + raw; }
        public boolean matches(String raw, String hash) { return hash.equals("H:" + raw); }
    }

    static class FakeTokens implements TokenIssuer {
        public String issue(String subject, String roles) { return "token:" + subject + ":" + roles; }
        public Verification verify(String token) {
            String[] p = token.split(":");
            if (p.length == 3 && p[0].equals("token")) return new Verification(true, p[1], p[2], "later", null);
            return Verification.invalid("Malformed");
        }
    }
}
