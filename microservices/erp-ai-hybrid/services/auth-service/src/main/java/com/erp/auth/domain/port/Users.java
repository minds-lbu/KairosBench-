package com.erp.auth.domain.port;

import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.model.Username;

import java.util.Optional;

/** Outbound port for {@link UserAccount} persistence. */
public interface Users {
    UserAccount save(UserAccount user);
    Optional<UserAccount> findByUsername(Username username);
}
