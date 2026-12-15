package com.erp.auth.infrastructure.persistence;

import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.model.Username;
import com.erp.auth.domain.port.Users;
import org.springframework.stereotype.Repository;

import java.util.Optional;

@Repository
public class UsersAdapter implements Users {

    private final UserJpaRepo repo;

    UsersAdapter(UserJpaRepo repo) { this.repo = repo; }

    @Override public UserAccount save(UserAccount u) {
        JpaUser e = u.id() == null ? new JpaUser() : repo.findById(u.id()).orElseGet(JpaUser::new);
        e.username = u.username().value();
        e.passwordHash = u.passwordHash();
        e.roles = u.roles();
        JpaUser saved = repo.save(e);
        u.assignId(saved.id);
        return u;
    }

    @Override public Optional<UserAccount> findByUsername(Username username) {
        return repo.findByUsername(username.value()).map(this::toDomain);
    }

    private UserAccount toDomain(JpaUser e) {
        return UserAccount.rehydrate(e.id, new Username(e.username), e.passwordHash, e.roles);
    }
}
