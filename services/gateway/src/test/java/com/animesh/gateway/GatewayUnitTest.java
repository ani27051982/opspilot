// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.micrometer.tracing.Tracer;
import java.net.InetSocketAddress;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.List;
import javax.crypto.Mac;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.boot.SpringApplication;
import org.springframework.cloud.gateway.filter.ratelimit.RateLimiter;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;
import org.springframework.cloud.gateway.support.ConfigurationService;
import org.springframework.context.support.GenericApplicationContext;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.publisher.Flux;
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

    /** The client of Redis can lose both the answer and the time-out when they come at the same moment. */
    @Test
    void anAnswerOfRedisThatNeverComesDoesNotHoldTheRequest() {
        ReactiveStringRedisTemplate silent = Mockito.mock(ReactiveStringRedisTemplate.class, call -> Flux.never());
        var context = new GenericApplicationContext();
        context.registerBean(ReactiveStringRedisTemplate.class, () -> silent);
        context.registerBean(RedisRateLimiter.REDIS_SCRIPT_NAME, RedisScript.class, () -> RedisScript.of("return {1, 1}", List.class));
        context.registerBean(ConfigurationService.class, () -> new ConfigurationService(null, () -> null, () -> null));
        context.refresh();
        TimedRateLimiter limiter = new TimedRateLimiter(1, 1);
        limiter.setApplicationContext(context);
        StepVerifier.create(limiter.isAllowed("address", "address-10.0.0.1")).expectNextMatches(RateLimiter.Response::isAllowed)
                .expectComplete().verify(Duration.ofSeconds(5));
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
