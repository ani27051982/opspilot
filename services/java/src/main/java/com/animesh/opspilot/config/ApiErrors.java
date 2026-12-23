// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import com.animesh.opspilot.config.Guards.NotCalledException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.TransactionException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClientException;
import org.springframework.web.servlet.mvc.method.annotation.ResponseEntityExceptionHandler;

/** Problem-detail answers. The base class handles malformed requests. */
@RestControllerAdvice
public class ApiErrors extends ResponseEntityExceptionHandler {
    private static final Logger LOG = LoggerFactory.getLogger(ApiErrors.class);

    @ExceptionHandler
    ProblemDetail problem(Problem error) {
        return ProblemDetail.forStatusAndDetail(error.getStatus(), error.getMessage());
    }

    /** The agent service refused the question, for example a time span it cannot use. */
    @ExceptionHandler
    ProblemDetail refused(HttpClientErrorException error) {
        LOG.warn("The agent service refused a request: {}", error.getStatusCode());
        String detail = null;
        ProblemDetail body = error.getResponseBodyAs(ProblemDetail.class);
        if (body != null) {
            detail = body.getDetail();
        }
        // A 401 or 403 there is about this service, never about the person.
        boolean ours = error.getStatusCode().value() == 401 || error.getStatusCode().value() == 403;
        return ProblemDetail.forStatusAndDetail(ours ? HttpStatus.BAD_GATEWAY : error.getStatusCode(),
                detail == null ? "The agent service refused this request" : detail);
    }

    @ExceptionHandler({NotCalledException.class, RestClientException.class})
    ResponseEntity<ProblemDetail> otherServiceAway(Exception error) {
        LOG.warn("Another service did not answer: {}", error.getMessage());
        return later("The service behind this page is not answering. Try again in a moment.");
    }

    @ExceptionHandler({DataAccessException.class, TransactionException.class})
    ResponseEntity<ProblemDetail> databaseAway(Exception error) {
        LOG.error("The database did not do what was asked", error);
        return later("The service cannot reach its database. Nothing was changed. Try again in a moment.");
    }

    private static ResponseEntity<ProblemDetail> later(String detail) {
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE).header(HttpHeaders.RETRY_AFTER, "10")
                .body(ProblemDetail.forStatusAndDetail(HttpStatus.SERVICE_UNAVAILABLE, detail));
    }
}
