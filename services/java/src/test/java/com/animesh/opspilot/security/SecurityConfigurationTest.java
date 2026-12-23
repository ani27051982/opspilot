// Author: Animesh Kumar Dubey
package com.animesh.opspilot.security;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mockStatic;

import com.animesh.opspilot.config.OpsPilotProperties;
import java.nio.charset.StandardCharsets;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.crypto.Mac;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.oauth2.jwt.Jwt;

class SecurityConfigurationTest {
    private static Jwt token(Map<String, Object> claims) {
        return Jwt.withTokenValue("t").header("alg", "none").subject("id-1").claims(all -> all.putAll(claims)).build();
    }

    @Test
    void aTokenBecomesACaller() {
        var signedIn = SecurityConfiguration.authenticated(token(Map.of("tenant", "northwind", "preferred_username", "ravi",
                "realm_access", Map.of("roles", List.of("responder", "viewer", "source")))));
        Caller caller = Caller.of(signedIn);
        assertThat(caller).isEqualTo(new Caller("northwind", "id-1", "ravi", caller.roles()));
        assertThat(caller.has(SecurityConfiguration.RESPONDER)).isTrue();
        assertThat(caller.has(SecurityConfiguration.APPROVER)).isFalse();
        assertThat(caller.has(SecurityConfiguration.SOURCE)).as("only a signature makes a source").isFalse();
    }

    @Test
    void withoutATenantNobodyGetsIn() {
        for (Map<String, Object> claims : List.<Map<String, Object>>of(Map.of("a", 1), Map.of("tenant", " "))) {
            assertThatThrownBy(() -> SecurityConfiguration.authenticated(token(claims)))
                    .isInstanceOf(BadCredentialsException.class);
        }
    }

    @Test
    void aTokenWithoutRolesGetsNone() {
        for (Object access : List.of("text", Map.of("roles", "text"))) {
            var signedIn = SecurityConfiguration.authenticated(token(Map.of("tenant", "a", "realm_access", access)));
            assertThat(signedIn.getAuthorities()).isEmpty();
            assertThat(signedIn.getName()).isEqualTo("id-1");
        }
    }

    @Test
    void aSystemThatSignedIsACaller() {
        var token = Caller.source("estate", "northwind");
        assertThat(Caller.of(token)).isEqualTo(new Caller("northwind", "estate", "estate", Set.of("ROLE_SOURCE")));
        assertThat(token.getCredentials()).isEqualTo("");
    }

    @Test
    void aSignedBodyCanBeReadOnceMore() throws Exception {
        OpsPilotProperties settings = new OpsPilotProperties(Map.of(), new OpsPilotProperties.Alerts(Duration.ofMinutes(5),
                Duration.ZERO, Duration.ZERO, Duration.ZERO), null, null, null, null, null, null);
        MockHttpServletRequest request = new MockHttpServletRequest("POST", "/api/v1/alerts");
        request.addHeader("X-Source", "nobody");
        request.setContent("ab".getBytes(StandardCharsets.UTF_8));
        new SignedSourceFilter(settings, Clock.systemUTC()).doFilter(request, new MockHttpServletResponse(), (again, answer) -> {
            var body = again.getInputStream();
            assertThat(body.isReady()).isTrue();
            assertThat(body.isFinished()).isFalse();
            assertThat(body.read()).isEqualTo('a');
            assertThat(body.readAllBytes()).isEqualTo(new byte[] {'b'});
            assertThat(body.isFinished()).isTrue();
            assertThatThrownBy(() -> body.setReadListener(null)).isInstanceOf(UnsupportedOperationException.class);
        });
    }

    @Test
    void withoutTheAlgorithmNothingIsSigned() {
        try (var macs = mockStatic(Mac.class)) {
            macs.when(() -> Mac.getInstance("HmacSHA256")).thenThrow(new NoSuchAlgorithmException());
            assertThatThrownBy(() -> SignedSourceFilter.hmac("s", "x", new byte[0])).isInstanceOf(IllegalStateException.class);
        }
    }
}
