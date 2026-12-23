// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.reactive.EnableWebFluxSecurity;
import org.springframework.security.config.web.server.ServerHttpSecurity;
import org.springframework.security.web.server.SecurityWebFilterChain;

/**
 * Every API call needs a token with a valid signature, issuer, lifetime and audience. The API checks
 * the same again, and also the roles and the tenant. The console's own files are public.
 */
@Configuration
@EnableWebFluxSecurity
public class SecurityConfig {
    @Bean
    SecurityWebFilterChain security(ServerHttpSecurity http) {
        return http.csrf(ServerHttpSecurity.CsrfSpec::disable)
                .httpBasic(ServerHttpSecurity.HttpBasicSpec::disable)
                .formLogin(ServerHttpSecurity.FormLoginSpec::disable)
                .authorizeExchange(paths -> paths
                        // These carry a signature instead of a token. The SignedSource filter checks it.
                        .pathMatchers(HttpMethod.POST, "/api/v1/alerts", "/api/v1/service-events", "/api/v1/change-events")
                                .permitAll()
                        .pathMatchers("/api/**").authenticated()
                        .pathMatchers("/fallback/**").denyAll()
                        .anyExchange().permitAll())
                .oauth2ResourceServer(oauth -> oauth
                        .authenticationEntryPoint((exchange, error) -> Problems.write(exchange.getResponse(),
                                HttpStatus.UNAUTHORIZED, "The access token is missing or not valid"))
                        .jwt(Customizer.withDefaults()))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((exchange, error) -> Problems.write(exchange.getResponse(),
                                HttpStatus.UNAUTHORIZED, "Sign in first")))
                .build();
    }
}
