// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.BulkheadRegistry;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import java.time.Duration;
import java.util.function.Supplier;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;

/** Makes a bulkhead and a circuit breaker for one kind of call. The time limit is in its HTTP client. */
@Component
public class Guards {
    private final CircuitBreakerRegistry breakers;
    private final BulkheadRegistry bulkheads;

    public Guards(CircuitBreakerRegistry breakers, BulkheadRegistry bulkheads) {
        this.breakers = breakers;
        this.bulkheads = bulkheads;
    }

    public Guard named(String name, OpsPilotProperties.Call call) {
        CircuitBreaker breaker = breakers.circuitBreaker(name, CircuitBreakerConfig.custom()
                .slidingWindowSize(call.window()).minimumNumberOfCalls(call.minimumCalls())
                .failureRateThreshold(50).waitDurationInOpenState(call.openFor())
                .permittedNumberOfCallsInHalfOpenState(3).automaticTransitionFromOpenToHalfOpenEnabled(true)
                // A 4xx answer means that the other side works and did not like the question.
                .ignoreExceptions(HttpClientErrorException.class).build());
        Bulkhead bulkhead = bulkheads.bulkhead(name, BulkheadConfig.custom().maxConcurrentCalls(call.atOnce())
                .maxWaitDuration(Duration.ZERO).build());
        return new Guard(breaker, bulkhead);
    }

    /** The call was refused here, so it never left this service. */
    public static class NotCalledException extends RuntimeException {
        NotCalledException(RuntimeException why) {
            super(why.getMessage(), why);
        }
    }

    public record Guard(CircuitBreaker breaker, Bulkhead bulkhead) {
        /** @throws NotCalledException when the breaker is open or too many calls are running */
        public <T> T call(Supplier<T> request) {
            try {
                return bulkhead.executeSupplier(() -> breaker.executeSupplier(request));
            } catch (CallNotPermittedException | BulkheadFullException refused) {
                throw new NotCalledException(refused);
            }
        }
    }
}
