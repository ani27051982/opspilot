// Author: Animesh Kumar Dubey
package com.animesh.opspilot.security;

import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.OpsPilotProperties.Source;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ReadListener;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.InvalidKeyException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Optional;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.security.core.context.SecurityContext;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * Lets monitoring and delivery systems in, which have no person to sign in. Each request carries the
 * name of its source, the time, and an HMAC over the time, the path and the body. The gateway checks
 * the same, so that a flood of made-up alerts ends there.
 */
class SignedSourceFilter extends OncePerRequestFilter {
    static final String SOURCE = "X-Source";
    static final String SIGNED_AT = "X-Signed-At";
    static final String SIGNATURE = "X-Signature";
    private static final int MOST_BYTES = 64 * 1024;
    private final OpsPilotProperties settings;
    private final Clock clock;

    SignedSourceFilter(OpsPilotProperties settings, Clock clock) {
        this.settings = settings;
        this.clock = clock;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        return request.getHeader(SOURCE) == null;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        byte[] body = request.getInputStream().readNBytes(MOST_BYTES + 1);
        if (body.length > MOST_BYTES) {
            response.sendError(HttpServletResponse.SC_REQUEST_ENTITY_TOO_LARGE);
            return;
        }
        String name = request.getHeader(SOURCE);
        Optional.ofNullable(settings.sources().get(name)).filter(source -> signed(source, request, body))
                .ifPresent(source -> {
                    SecurityContext context = SecurityContextHolder.createEmptyContext();
                    context.setAuthentication(Caller.source(name, source.tenant()));
                    SecurityContextHolder.setContext(context);
                });
        // Without a good signature nobody is signed in, and Spring Security refuses the request.
        chain.doFilter(new Repeated(request, body), response);
    }

    private boolean signed(Source source, HttpServletRequest request, byte[] body) {
        String at = String.valueOf(request.getHeader(SIGNED_AT));
        String given = String.valueOf(request.getHeader(SIGNATURE));
        if (!at.matches("[0-9]{1,12}") || Duration.between(Instant.ofEpochSecond(Long.parseLong(at)), clock.instant())
                .abs().compareTo(settings.alerts().signedWithin()) > 0) {
            return false;
        }
        String expected = hmac(source.secret(), at + "." + request.getRequestURI() + ".", body);
        return MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8), given.getBytes(StandardCharsets.UTF_8));
    }

    static String hmac(String secret, String prefix, byte[] body) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            mac.update(prefix.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(mac.doFinal(body));
        } catch (NoSuchAlgorithmException | InvalidKeyException error) {
            throw new IllegalStateException(error);
        }
    }

    /** The body was read for its signature, so the controller gets the copy. */
    private static final class Repeated extends HttpServletRequestWrapper {
        private final byte[] body;

        Repeated(HttpServletRequest request, byte[] body) {
            super(request);
            this.body = body;
        }

        @Override
        public ServletInputStream getInputStream() {
            ByteArrayInputStream copy = new ByteArrayInputStream(body);
            return new ServletInputStream() {
                @Override
                public int read() {
                    return copy.read();
                }

                @Override
                public int read(byte[] into, int offset, int length) {
                    return copy.read(into, offset, length);
                }

                @Override
                public boolean isFinished() {
                    return copy.available() == 0;
                }

                @Override
                public boolean isReady() {
                    return true;
                }

                @Override
                public void setReadListener(ReadListener listener) {
                    throw new UnsupportedOperationException("The body is in memory already");
                }
            };
        }
    }
}
