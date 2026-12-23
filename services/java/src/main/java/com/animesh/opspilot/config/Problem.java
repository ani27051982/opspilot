// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import org.springframework.http.HttpStatus;

/** A request that cannot be done, with the status and the words that the caller gets. */
public class Problem extends RuntimeException {
    private final HttpStatus status;

    public Problem(HttpStatus status, String message) {
        super(message);
        this.status = status;
    }

    public static Problem notFound(String what) {
        return new Problem(HttpStatus.NOT_FOUND, "There is no such " + what);
    }

    public static Problem conflict(String why) {
        return new Problem(HttpStatus.CONFLICT, why);
    }

    public static Problem forbidden(String why) {
        return new Problem(HttpStatus.FORBIDDEN, why);
    }

    public static Problem unusable(String why) {
        return new Problem(HttpStatus.UNPROCESSABLE_CONTENT, why);
    }

    public HttpStatus getStatus() {
        return status;
    }
}
