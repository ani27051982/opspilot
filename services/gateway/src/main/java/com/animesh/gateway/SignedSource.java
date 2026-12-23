// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Map;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.cloud.gateway.filter.GatewayFilter;
import org.springframework.cloud.gateway.filter.factory.AbstractGatewayFilterFactory;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.core.io.buffer.DataBufferLimitException;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.HttpStatus;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.http.server.reactive.ServerHttpRequestDecorator;
import org.springframework.stereotype.Component;
import reactor.core.publisher.Flux;

/**
 * Lets events in from monitoring and delivery systems, which have no person to sign in. Each one is
 * signed with the secret of its source, over the time, the path and the body. A flood of made-up alerts
 * ends here; the API checks the same once more.
 */
@Component
@EnableConfigurationProperties(SignedSource.Settings.class)
public class SignedSource extends AbstractGatewayFilterFactory<Object> {
    static final String SOURCE = "X-Source";
    private static final int MOST_BYTES = 64 * 1024;
    private final Settings settings;
    private final Clock clock;

    /** @param sources the secret of each source by its name */
    @ConfigurationProperties("gateway.signed")
    public record Settings(Duration within, @DefaultValue Map<String, String> sources) {
    }

    @Autowired
    public SignedSource(Settings settings) {
        this(settings, Clock.systemUTC());
    }

    SignedSource(Settings settings, Clock clock) {
        super(Object.class);
        this.settings = settings;
        this.clock = clock;
    }

    @Override
    public GatewayFilter apply(Object nothing) {
        return (exchange, chain) -> DataBufferUtils.join(exchange.getRequest().getBody(), MOST_BYTES).map(SignedSource::bytes)
                .defaultIfEmpty(new byte[0]).flatMap(body -> {
                    ServerHttpRequest request = exchange.getRequest();
                    if (!signed(request, body)) {
                        return Problems.write(exchange.getResponse(), HttpStatus.UNAUTHORIZED,
                                "The signature is missing or not valid");
                    }
                    ServerHttpRequest again = new ServerHttpRequestDecorator(request) {
                        @Override
                        public Flux<DataBuffer> getBody() {
                            return Flux.defer(() -> Flux.just(exchange.getResponse().bufferFactory().wrap(body)));
                        }
                    };
                    return chain.filter(exchange.mutate().request(again).build());
                }).onErrorResume(DataBufferLimitException.class, tooLarge -> Problems.write(exchange.getResponse(),
                        HttpStatus.CONTENT_TOO_LARGE, "An event has at most 64 KB"));
    }

    private static byte[] bytes(DataBuffer buffer) {
        byte[] bytes = new byte[buffer.readableByteCount()];
        buffer.read(bytes);
        DataBufferUtils.release(buffer);
        return bytes;
    }

    private boolean signed(ServerHttpRequest request, byte[] body) {
        String source = String.valueOf(request.getHeaders().getFirst(SOURCE));
        String at = String.valueOf(request.getHeaders().getFirst("X-Signed-At"));
        String given = String.valueOf(request.getHeaders().getFirst("X-Signature"));
        String secret = settings.sources().get(source);
        if (secret == null || !at.matches("[0-9]{1,12}") || Duration.between(Instant.ofEpochSecond(Long.parseLong(at)),
                clock.instant()).abs().compareTo(settings.within()) > 0) {
            return false;
        }
        String expected = hmac(secret, at + "." + request.getURI().getRawPath() + ".", body);
        return MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8), given.getBytes(StandardCharsets.UTF_8));
    }

    static String hmac(String secret, String prefix, byte[] body) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            mac.update(prefix.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(mac.doFinal(body));
        } catch (GeneralSecurityException error) {
            throw new IllegalStateException(error);
        }
    }
}
