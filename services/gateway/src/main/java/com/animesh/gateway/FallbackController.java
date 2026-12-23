// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.cloud.gateway.support.ServerWebExchangeUtils;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ServerWebExchange;

/** What a caller hears when the API does not answer or its circuit breaker is open. */
@RestController
public class FallbackController {
    private static final Logger LOG = LoggerFactory.getLogger(FallbackController.class);
    private static final String RETRY_AFTER_SECONDS = "10";

    /** The change may have been saved, so the safe advice is to look first. */
    @RequestMapping("/fallback/writes")
    ResponseEntity<String> writes(ServerWebExchange exchange) {
        log(exchange);
        return unavailable("The service did not answer, and the change may have been saved. Reload before you "
                + "repeat it. An event can be sent again safely with the same Idempotency-Key.");
    }

    @RequestMapping("/fallback/reads")
    ResponseEntity<String> reads(ServerWebExchange exchange) {
        log(exchange);
        return unavailable("The service did not answer. Try again shortly.");
    }

    private static void log(ServerWebExchange exchange) {
        LOG.warn("The API gave no answer: {}", String.valueOf(
                exchange.<Throwable>getAttribute(ServerWebExchangeUtils.CIRCUITBREAKER_EXECUTION_EXCEPTION_ATTR)));
    }

    private static ResponseEntity<String> unavailable(String detail) {
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .header(HttpHeaders.RETRY_AFTER, RETRY_AFTER_SECONDS)
                .contentType(MediaType.APPLICATION_PROBLEM_JSON)
                .body(Problems.json(HttpStatus.SERVICE_UNAVAILABLE, detail));
    }
}
