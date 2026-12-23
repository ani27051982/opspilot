// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.micrometer.tracing.Tracer;
import java.net.InetSocketAddress;
import java.security.NoSuchAlgorithmException;
import javax.crypto.Mac;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.boot.SpringApplication;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.publisher.Mono;
import reactor.test.StepVerifier;

class GatewayUnitTest {
    @Test
    void withoutATraceTheRequestStillPasses() {
        MockServerWebExchange exchange = MockServerWebExchange.from(MockServerHttpRequest.get("/health"));
        StepVerifier.create(new IdentityFilter(Tracer.NOOP).filter(exchange, next -> Mono.empty())).verifyComplete();
        IdentityFilter untraced = new IdentityFilter(Mockito.mock(Tracer.class));
        StepVerifier.create(untraced.filter(exchange, next -> Mono.empty())).verifyComplete();
        assertThat(untraced.getOrder()).isNegative();
    }

    @Test
    void addressesHaveANameForTheLimiter() {
        assertThat(RateLimitConfig.addressOf(null)).isEqualTo("unknown");
        assertThat(RateLimitConfig.addressOf(new InetSocketAddress("10.0.0.1", 1))).isEqualTo("10.0.0.1");
    }

    @Test
    void withoutTheAlgorithmNothingPasses() {
        try (var macs = Mockito.mockStatic(Mac.class)) {
            macs.when(() -> Mac.getInstance("HmacSHA256")).thenThrow(new NoSuchAlgorithmException());
            assertThatThrownBy(() -> SignedSource.hmac("s", "x", new byte[0])).isInstanceOf(IllegalStateException.class);
        }
    }

    @Test
    void startsWithSpring() {
        try (var spring = Mockito.mockStatic(SpringApplication.class)) {
            GatewayApplication.main(new String[] {"--x"});
            spring.verify(() -> SpringApplication.run(GatewayApplication.class, "--x"));
        }
        assertThat(new GatewayApplication()).isNotNull();
    }
}
