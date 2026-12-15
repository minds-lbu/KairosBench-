package com.erp.auth.infrastructure;

import com.erp.auth.application.AuthService;
import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.port.TokenIssuer;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** Transactional facade over the framework-light {@link AuthService}. */
@Service
public class AuthUseCases {

    private final AuthService svc;

    public AuthUseCases(AuthService svc) { this.svc = svc; }

    @Transactional
    public UserAccount register(String username, String password, String roles) {
        return svc.register(username, password, roles);
    }

    @Transactional(readOnly = true)
    public AuthService.LoginResult login(String username, String password) {
        return svc.login(username, password);
    }

    public TokenIssuer.Verification validate(String token) { return svc.validate(token); }

    @Transactional
    public void ensureSeedUser(String username, String password, String roles) {
        svc.ensureSeedUser(username, password, roles);
    }
}
