// Author: Animesh Kumar Dubey
package com.animesh.opspilot.security;

import java.util.Set;
import java.util.stream.Collectors;
import org.springframework.security.authentication.AbstractAuthenticationToken;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;

/** Who is calling, and for which company. Every query is limited to the caller's tenant. */
public record Caller(String tenant, String id, String name, Set<String> roles) {
    static Caller of(AbstractAuthenticationToken token) {
        if (token instanceof JwtAuthenticationToken person) {
            return new Caller(person.getToken().getClaimAsString(SecurityConfiguration.TENANT),
                    person.getToken().getSubject(), person.getName(), person.getAuthorities().stream()
                            .map(GrantedAuthority::getAuthority).collect(Collectors.toUnmodifiableSet()));
        }
        return (Caller) token.getPrincipal();
    }

    /** A system whose signature was checked. */
    static AbstractAuthenticationToken source(String name, String tenant) {
        Caller caller = new Caller(tenant, name, name, Set.of("ROLE_" + SecurityConfiguration.SOURCE));
        AbstractAuthenticationToken token = new AbstractAuthenticationToken(
                caller.roles().stream().map(SimpleGrantedAuthority::new).toList()) {
            @Override
            public Object getCredentials() {
                return "";
            }

            @Override
            public Object getPrincipal() {
                return caller;
            }
        };
        token.setAuthenticated(true);
        return token;
    }

    public boolean has(String role) {
        return roles.contains("ROLE_" + role);
    }
}
