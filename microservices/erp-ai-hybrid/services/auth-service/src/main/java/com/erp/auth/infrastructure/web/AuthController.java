package com.erp.auth.infrastructure.web;

import com.erp.auth.application.AuthService.LoginResult;
import com.erp.auth.domain.model.UserAccount;
import com.erp.auth.domain.port.TokenIssuer;
import com.erp.auth.infrastructure.AuthUseCases;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.Map;

/** Inbound web adapter — thin. Preserves the original /auth HTTP contract. */
@RestController
@RequestMapping("/auth")
public class AuthController {

    private final AuthUseCases useCases;

    public AuthController(AuthUseCases useCases) { this.useCases = useCases; }

    @PostMapping("/register")
    public Map<String, String> register(@RequestBody Map<String, String> body) {
        UserAccount u = useCases.register(body.get("username"), body.get("password"), body.get("roles"));
        return Map.of("username", u.username().value(), "roles", u.roles());
    }

    @PostMapping("/login")
    public Map<String, Object> login(@RequestBody Map<String, String> body) {
        LoginResult r = useCases.login(body.getOrDefault("username", ""), body.getOrDefault("password", ""));
        return Map.of("token", r.token(), "tokenType", r.tokenType(), "roles", r.roles());
    }

    @GetMapping("/validate")
    public Map<String, Object> validate(@RequestHeader(value = "Authorization", required = false) String auth) {
        String token = auth == null ? "" : auth.replace("Bearer ", "").trim();
        TokenIssuer.Verification v = useCases.validate(token);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("valid", v.valid());
        if (v.valid()) {
            out.put("subject", v.subject());
            out.put("roles", v.roles());
            out.put("expiresAt", v.expiresAt());
        } else {
            out.put("reason", v.reason());
        }
        return out;
    }
}
