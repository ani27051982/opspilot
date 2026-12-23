// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import io.micrometer.tracing.Span;
import io.micrometer.tracing.Tracer;
import java.util.List;
import org.springframework.core.Ordered;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import org.springframework.web.server.WebFilter;
import org.springframework.web.server.WebFilterChain;
import reactor.core.publisher.Mono;

/**
 * Removes headers that only our own services may set, and tells every caller the trace id of their
 * request. Who the caller is comes from the signed token alone.
 */
@Component
public class IdentityFilter implements WebFilter, Ordered {
    static final String TRACE_HEADER = "X-Trace-Id";
    static final List<String> OURS = List.of("X-Service-Token", "X-Tenant-Id", "X-Forwarded-User");
    private final Tracer tracer;

    public IdentityFilter(Tracer tracer) {
        this.tracer = tracer;
    }

    /** Before Spring Security, so that a refused request carries a trace id too. */
    @Override
    public int getOrder() {
        return -200;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, WebFilterChain chain) {
        Span span = tracer.currentSpan();
        if (span != null) {
            exchange.getResponse().getHeaders().set(TRACE_HEADER, span.context().traceId());
        }
        ServerHttpRequest cleaned = exchange.getRequest().mutate().headers(h -> OURS.forEach(h::remove)).build();
        return chain.filter(exchange.mutate().request(cleaned).build());
    }
}
