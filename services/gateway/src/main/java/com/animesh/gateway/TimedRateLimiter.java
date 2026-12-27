// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;
import org.springframework.cloud.gateway.support.ConfigurationService;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import reactor.core.publisher.Mono;

/**
 * The limiter of Spring Cloud Gateway with a time limit of its own. When the answer of Redis and the time-out
 * of its client meet, the client can report neither, and the request would wait for ever: nothing else
 * limits this part of the way. Without an answer the request passes without being counted.
 */
class TimedRateLimiter extends RedisRateLimiter {
    private static final Logger LOG = LoggerFactory.getLogger(TimedRateLimiter.class);
    /** Longer than the client's own time-out, which is 200 ms and normally comes first. */
    static final Duration LONGEST = Duration.ofMillis(500);

    /** Takes the limits of each route from its settings. */
    TimedRateLimiter(ReactiveStringRedisTemplate redis, RedisScript<List<Long>> script, ConfigurationService settings) {
        super(redis, script, settings);
    }

    /** Has the same limits everywhere. */
    TimedRateLimiter(int rate, int burst) {
        super(rate, burst, 1);
    }

    @Override
    public Mono<Response> isAllowed(String routeId, String id) {
        return super.isAllowed(routeId, id).timeout(LONGEST, Mono.fromSupplier(() -> {
            LOG.warn("Redis neither answered nor failed, so a request passes without being counted");
            return new Response(true, Map.of());
        }));
    }
}
