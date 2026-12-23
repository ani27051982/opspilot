// Author: Animesh Kumar Dubey
package com.animesh.opspilot.security;

import com.animesh.opspilot.config.OpsPilotProperties;
import jakarta.servlet.DispatcherType;
import java.time.Clock;
import java.util.List;
import java.util.Map;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.security.oauth2.server.resource.web.authentication.BearerTokenAuthenticationFilter;
import org.springframework.security.web.SecurityFilterChain;

/**
 * Who may do what. The gateway checks the token first; this service checks it again and decides. A
 * token without a tenant is refused, because nothing here belongs to nobody.
 */
@Configuration
public class SecurityConfiguration {
    public static final String TENANT = "tenant";
    public static final String VIEWER = "VIEWER";
    public static final String RESPONDER = "RESPONDER";
    public static final String APPROVER = "APPROVER";
    public static final String PLATFORM_ADMIN = "PLATFORM_ADMIN";
    public static final String AUDITOR = "AUDITOR";
    /** Given to a system by {@link SignedSourceFilter} only. A token that claims it gets nowhere. */
    public static final String SOURCE = "SOURCE";

    @Bean
    SecurityFilterChain security(HttpSecurity http, OpsPilotProperties settings, Clock clock) throws Exception {
        return http.csrf(csrf -> csrf.disable())
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .addFilterBefore(new SignedSourceFilter(settings, clock), BearerTokenAuthenticationFilter.class)
                .authorizeHttpRequests(paths -> paths
                        // An error page is not a sign-in problem: without this, a 500 reads as a 401.
                        .dispatcherTypeMatchers(DispatcherType.ERROR).permitAll()
                        .requestMatchers("/actuator/health/**", "/actuator/health", "/actuator/info").permitAll()
                        .requestMatchers(HttpMethod.POST, "/api/v1/alerts", "/api/v1/service-events",
                                "/api/v1/change-events").hasRole(SOURCE)
                        .requestMatchers(HttpMethod.POST, "/api/v1/incidents/**").hasRole(RESPONDER)
                        // A responder may take back an own request here.
                        .requestMatchers(HttpMethod.POST, "/api/v1/changes/*/approvals").hasAnyRole(APPROVER, RESPONDER)
                        // Anyone who works on an incident may stop all changes. Allowing them again is checked later.
                        .requestMatchers(HttpMethod.PUT, "/api/v1/freeze").hasAnyRole(RESPONDER, PLATFORM_ADMIN)
                        .requestMatchers(HttpMethod.PUT, "/api/v1/services/*", "/api/v1/runbooks/*")
                                .hasRole(PLATFORM_ADMIN)
                        .requestMatchers("/api/v1/audit/**").hasRole(AUDITOR)
                        .requestMatchers(HttpMethod.GET, "/api/v1/**").hasRole(VIEWER)
                        .anyRequest().denyAll())
                .oauth2ResourceServer(oauth -> oauth
                        .jwt(jwt -> jwt.jwtAuthenticationConverter(SecurityConfiguration::authenticated)))
                .build();
    }

    static JwtAuthenticationToken authenticated(Jwt jwt) {
        String tenant = jwt.getClaimAsString(TENANT);
        if (tenant == null || tenant.isBlank()) {
            throw new BadCredentialsException("The token names no tenant");
        }
        Object access = jwt.getClaims().get("realm_access");
        List<?> roles = access instanceof Map<?, ?> map && map.get("roles") instanceof List<?> list ? list : List.of();
        String name = jwt.getClaimAsString("preferred_username");
        return new JwtAuthenticationToken(jwt, roles.stream()
                .map(role -> "ROLE_" + String.valueOf(role).toUpperCase().replace('-', '_'))
                .filter(role -> !role.equals("ROLE_" + SOURCE)).map(SimpleGrantedAuthority::new)
                .toList(), name == null ? jwt.getSubject() : name);
    }
}
