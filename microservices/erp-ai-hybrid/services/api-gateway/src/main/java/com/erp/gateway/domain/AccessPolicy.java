package com.erp.gateway.domain;

import java.util.List;

/**
 * Access policy for the single ingress: whether the JWT gate is enabled and
 * which path prefixes are open (no token required). Pure domain logic — no HTTP,
 * no framework — so it is trivially unit-testable.
 */
public class AccessPolicy {

    private final boolean enabled;
    private final List<String> openPrefixes;

    public AccessPolicy(boolean enabled, List<String> openPrefixes) {
        this.enabled = enabled;
        this.openPrefixes = List.copyOf(openPrefixes);
    }

    public boolean enabled() { return enabled; }

    /** A request needs a valid token iff the gate is enabled and the path is not open. */
    public boolean isProtected(String path) {
        return enabled && openPrefixes.stream().noneMatch(path::startsWith);
    }
}
