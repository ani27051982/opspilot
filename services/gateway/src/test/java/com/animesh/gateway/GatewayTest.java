// Author: Animesh Kumar Dubey
package com.animesh.gateway;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.stream.Stream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.context.ApplicationContext;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.GenericContainer;
import reactor.core.publisher.Mono;

/** The gateway as it runs: real HTTP on both sides, a real Redis and tokens signed by a stub issuer. */
@SpringBootTest(webEnvironment = WebEnvironment.RANDOM_PORT, properties = {
        "spring.cloud.gateway.server.webflux.httpclient.response-timeout=700ms", "gateway.limiter-check=PT0.2S",
        "management.server.port=0", "gateway.signed.sources.eager=one", "gateway.signed.sources.calm=two",
        "gateway.signed.sources.busy=three", "MAX_CONCURRENT_CALLS=60", "MAX_CONCURRENT_EVENTS=60", "management.logging.export.otlp.enabled=true",
        "management.tracing.export.enabled=true", "management.otlp.metrics.export.enabled=true",
        "management.otlp.metrics.export.step=1s", "spring.data.redis.timeout=2s",
        "management.opentelemetry.logging.export.schedule-delay=PT0.2S",
        "resilience4j.circuitbreaker.instances.opspilot-api.wait-duration-in-open-state=60s"})
@DirtiesContext
class GatewayTest {
    private static final GenericContainer<?> REDIS = new GenericContainer<>("redis:8-alpine").withExposedPorts(6379);
    private static final List<String> SEEN = new CopyOnWriteArrayList<>();
    private static final List<String> LOGS = new CopyOnWriteArrayList<>();
    private static final List<String> METRICS = new CopyOnWriteArrayList<>();
    private static final List<String> BODIES = new CopyOnWriteArrayList<>();
    private static final RSAKey KEY = key();
    private static final HttpServer STUB = start();
    private static volatile int code;
    private static volatile long delay;
    private final HttpClient http = HttpClient.newHttpClient();
    @Value("${local.server.port}")
    private int port;
    @Value("${local.management.port}")
    private int managementPort;
    @Autowired
    private CircuitBreakerRegistry breakers;
    @Autowired
    private MeterRegistry meters;
    @Autowired
    private ApplicationContext context;
    @Autowired
    private LogExport logExport;

    private static RSAKey key() {
        try {
            return new RSAKeyGenerator(2048).keyID("k1").generate();
        } catch (JOSEException error) {
            throw new IllegalStateException(error);
        }
    }

    private static HttpServer start() {
        REDIS.start();
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
            server.createContext("/certs", exchange -> answer(exchange, 200, new JWKSet(KEY.toPublicJWK()).toString()));
            server.createContext("/v1/traces", exchange -> answer(exchange, 200, "{}"));
            server.createContext("/v1/logs", exchange -> keep(exchange, LOGS));
            server.createContext("/v1/metrics", exchange -> keep(exchange, METRICS));
            server.createContext("/", exchange -> answer(exchange, 200, "the console"));
            server.createContext("/api", exchange -> {
                var headers = exchange.getRequestHeaders();
                SEEN.add(exchange.getRequestMethod() + " " + exchange.getRequestURI() + " tenant="
                        + headers.getFirst("X-Tenant-Id") + " trace=" + headers.getFirst("traceparent"));
                BODIES.add(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                try {
                    Thread.sleep(delay);
                } catch (InterruptedException stopped) {
                    Thread.currentThread().interrupt();
                }
                answer(exchange, code, "{\"ok\":true}");
            });
            server.start();
            return server;
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }

    private static void keep(HttpExchange exchange, List<String> into) throws IOException {
        into.add(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
        answer(exchange, 200, "{}");
    }

    private static void answer(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.getResponseHeaders().add("Server", "secret-version");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
        exchange.close();
    }

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        String stub = "http://127.0.0.1:" + STUB.getAddress().getPort();
        registry.add("API_URL", () -> stub);
        registry.add("CONSOLE_URL", () -> stub);
        registry.add("OIDC_ISSUER_URI", () -> "http://issuer/realms/opspilot");
        registry.add("OIDC_JWK_SET_URI", () -> stub + "/certs");
        registry.add("REDIS_URL", () -> "redis://" + REDIS.getHost() + ":" + REDIS.getMappedPort(6379));
        registry.add("OTEL_EXPORTER_OTLP_ENDPOINT", () -> stub);
    }

    @BeforeEach
    void reset() {
        SEEN.clear();
        BODIES.clear();
        code = 200;
        delay = 0;
        breakers.circuitBreaker("opspilot-api").reset();
        breakers.circuitBreaker("opspilot-events").reset();
    }

    private HttpResponse<String> call(String method, String path, String body, String... headers) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .method(method, body == null ? BodyPublishers.noBody() : BodyPublishers.ofString(body));
        if (headers.length > 0) {
            request.headers(headers);
        }
        return http.send(request.build(), BodyHandlers.ofString());
    }

    private static String token(String audience, String user, String tenant, Instant expires, RSAKey signer)
            throws JOSEException {
        SignedJWT jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID("k1").build(),
                new JWTClaimsSet.Builder().issuer("http://issuer/realms/opspilot").audience(audience).subject(user)
                        .claim("tenant", tenant).expirationTime(Date.from(expires)).build());
        jwt.sign(new RSASSASigner(signer));
        return "Bearer " + jwt.serialize();
    }

    /** Somebody nobody has counted yet. */
    private static String someone() throws JOSEException {
        return someone("t-" + UUID.randomUUID());
    }

    private static String someone(String tenant) throws JOSEException {
        return token("opspilot-api", "u-" + UUID.randomUUID(), tenant, Instant.now().plusSeconds(300), KEY);
    }

    @Test
    void passesCallsOnWithATraceAndWithoutForgedIdentity() throws Exception {
        var answer = call("GET", "/api/v1/incidents?limit=5", null, "Authorization", someone(), "X-Tenant-Id",
                "someone-else");
        assertThat(answer.statusCode()).isEqualTo(200);
        assertThat(SEEN).hasSize(1).first().asString().contains("tenant=null");
        String trace = answer.headers().firstValue("X-Trace-Id").orElseThrow();
        assertThat(trace).hasSize(32);
        assertThat(SEEN.getFirst()).as("the same trace goes on").contains(trace);
        assertThat(answer.headers().firstValue("Server")).isEmpty();
        assertThat(answer.headers().firstValue("Cache-Control")).contains("no-store");
    }

    @Test
    void theConsoleIsPublicAndTheApiNeedsAValidToken() throws Exception {
        assertThat(call("GET", "/", null).body()).isEqualTo("the console");
        assertThat(call("GET", "/assets/index.js", null).body()).isEqualTo("the console");
        assertThat(call("POST", "/", "x").statusCode()).isEqualTo(404);
        assertThat(call("GET", "/fallback/writes", null).statusCode()).isEqualTo(401);

        var nobody = call("GET", "/api/v1/incidents", null);
        assertThat(nobody.statusCode()).isEqualTo(401);
        assertThat(nobody.body()).contains("Sign in first");
        assertThat(nobody.headers().firstValue("Content-Type")).contains("application/problem+json");
        assertThat(nobody.headers().firstValue("X-Trace-Id")).isPresent();

        Instant later = Instant.now().plusSeconds(300);
        RSAKey stranger = new RSAKeyGenerator(2048).keyID("k1").generate();
        for (String bad : List.of(token("agent-service", "u", "t", later, KEY),
                token("opspilot-api", "u", "t", Instant.now().minusSeconds(300), KEY),
                token("opspilot-api", "u", "t", later, stranger), "Bearer nonsense")) {
            var refused = call("GET", "/api/v1/incidents", null, "Authorization", bad);
            assertThat(refused.statusCode()).isEqualTo(401);
            assertThat(refused.body()).contains("not valid");
        }
        assertThat(SEEN).isEmpty();
    }

    @Test
    void callsAreLimitedPerPersonAndOthersAreNotAffected() throws Exception {
        String busy = someone("shared");
        HttpRequest list = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/incidents"))
                .header("Authorization", busy).build();
        var answers = Stream.generate(() -> http.sendAsync(list, BodyHandlers.ofString())).limit(100).toList();
        long refused = answers.stream().filter(answer -> answer.join().statusCode() == 429).count();
        assertThat(refused).as("100 at once, 40 are allowed and 20 more every second").isBetween(15L, 60L);
        assertThat(call("GET", "/api/v1/incidents", null, "Authorization", someone("shared")).statusCode()).isEqualTo(200);
    }

    private HttpRequest event(String source, String secret, String path, String body) {
        String at = Long.toString(Instant.now().getEpochSecond());
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).header("X-Source", source)
                .header("X-Signed-At", at).header("X-Signature", SignedSource.hmac(secret, at + "." + path + ".",
                        body.getBytes(StandardCharsets.UTF_8))).POST(BodyPublishers.ofString(body)).build();
    }

    @Test
    void eventsNeedASignatureAndArriveAsTheyWereSent() throws Exception {
        assertThat(http.send(event("calm", "two", "/api/v1/alerts", "{\"a\":\"\u00e4\"}"), BodyHandlers.ofString()).statusCode())
                .isEqualTo(200);
        assertThat(BODIES).containsExactly("{\"a\":\"\u00e4\"}");
        for (HttpRequest wrong : List.of(event("calm", "one", "/api/v1/alerts", "{}"), event("nobody", "two", "/api/v1/alerts", "{}"),
                HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/alerts")).header("X-Source", "calm")
                        .POST(BodyPublishers.noBody()).build(),
                HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/alerts")).header("X-Source", "calm")
                        .header("X-Signed-At", "1000").header("X-Signature", SignedSource.hmac("two", "1000./api/v1/alerts.", new byte[0]))
                        .POST(BodyPublishers.noBody()).build())) {
            var refused = http.send(wrong, BodyHandlers.ofString());
            assertThat(refused.statusCode()).isEqualTo(401);
            assertThat(refused.body()).contains("The signature is missing or not valid");
        }
        assertThat(http.send(event("calm", "two", "/api/v1/alerts", "x".repeat(70_000)), BodyHandlers.ofString()).statusCode())
                .isEqualTo(413);
        assertThat(SEEN).hasSize(1);
        assertThat(call("GET", "/api/v1/alerts", null).statusCode()).as("only sending is signed").isEqualTo(401);
    }

    @Test
    void eventsHaveALimitPerSourceThatPeopleDoNotShare() throws Exception {
        // Fifty at a time, so that the bulkhead has room for all of them.
        List<Integer> codes = new ArrayList<>();
        for (int round = 0; round < 8; round++) {
            Stream.generate(() -> http.sendAsync(event("eager", "one", "/api/v1/alerts", "{}"), BodyHandlers.ofString()))
                    .limit(50).toList().forEach(answer -> codes.add(answer.join().statusCode()));
        }
        assertThat(codes).as("200 at once and 100 more every second").containsOnly(200, 429);
        assertThat(codes.stream().filter(code -> code == 200).count()).isGreaterThanOrEqualTo(200);
        assertThat(call("GET", "/api/v1/incidents", null, "Authorization", someone()).statusCode()).isEqualTo(200);
        assertThat(http.send(event("calm", "two", "/api/v1/change-events", "{}"), BodyHandlers.ofString()).statusCode()).isEqualTo(200);
    }

    @Test
    void anAlertStormLeavesRoomForPeople() throws Exception {
        delay = 500;
        HttpRequest alert = event("busy", "three", "/api/v1/alerts", "{}");
        http.send(alert, BodyHandlers.ofString()); // so that nothing is slow for being the first
        var events = Stream.generate(() -> http.sendAsync(alert, BodyHandlers.ofString())).limit(190).toList();
        var change = call("POST", "/api/v1/incidents/i-1/changes", "{}", "Authorization", someone());
        assertThat(change.statusCode()).isEqualTo(200);
        assertThat(events.stream().map(answer -> answer.join().statusCode())).as("60 fit").contains(200, 503);
        assertThat(breakers.circuitBreaker("opspilot-events").getState().name()).isEqualTo("CLOSED");
    }

    @Test
    void aReportMayTakeLongerThanOtherAnswers() throws Exception {
        delay = 1500;
        assertThat(call("GET", "/api/v1/reports/reliability", null, "Authorization", someone()).statusCode()).isEqualTo(200);
        assertThat(call("GET", "/api/v1/incidents", null, "Authorization", someone()).statusCode()).isEqualTo(503);
    }

    @Test
    void anAddressThatFloodsIsStoppedBeforeItsTokenIsLookedAt() throws Exception {
        AddressLimitFilter strict = new AddressLimitFilter(context, 1, 2, 1);
        var answers = new ArrayList<Object>();
        for (String address : List.of("10.1.1.1", "10.1.1.1", "10.1.1.1", "10.1.1.1", "10.2.2.2")) {
            MockServerWebExchange exchange = MockServerWebExchange.from(MockServerHttpRequest.get("/api/v1/incidents")
                    .header("X-Forwarded-For", "6.6.6.6, " + address));
            strict.filter(exchange, next -> Mono.fromRunnable(() -> answers.add("passed " + address))).block();
            if (exchange.getResponse().getStatusCode() != null) {
                answers.add(exchange.getResponse().getStatusCode().value());
            }
        }
        assertThat(answers).startsWith("passed 10.1.1.1", "passed 10.1.1.1").contains(429)
                .endsWith("passed 10.2.2.2");
    }

    @Test
    void bigBodiesAreRefused() throws Exception {
        assertThat(call("POST", "/api/v1/incidents/i-1/notes", "x".repeat(270_000), "Authorization", someone()).statusCode())
                .isEqualTo(413);
        assertThat(SEEN).isEmpty();
    }

    @Test
    void readsAreRetriedAndChangesNever() throws Exception {
        code = 503;
        assertThat(call("GET", "/api/v1/incidents/1", null, "Authorization", someone()).statusCode()).isEqualTo(503);
        assertThat(SEEN).hasSize(3);
        SEEN.clear();
        assertThat(call("POST", "/api/v1/incidents/i-1/notes", "{}", "Authorization", someone()).statusCode()).isEqualTo(503);
        assertThat(SEEN).hasSize(1);
    }

    @Test
    void aSilentServiceGetsAPlannedAnswerAndThenARest() throws Exception {
        delay = 1500;
        var answer = call("POST", "/api/v1/incidents/i-1/notes", "{}", "Authorization", someone());
        assertThat(answer.statusCode()).isEqualTo(503);
        assertThat(answer.body()).contains("same Idempotency-Key");
        assertThat(answer.headers().firstValue("Retry-After")).contains("10");
        for (int i = 0; i < 9; i++) {
            call("POST", "/api/v1/incidents/i-1/notes", "{}", "Authorization", someone());
        }
        int asked = SEEN.size();
        long started = System.nanoTime();
        assertThat(call("GET", "/api/v1/incidents/1", null, "Authorization", someone()).body()).contains("Try again");
        assertThat((System.nanoTime() - started) / 1_000_000).as("answers at once").isLessThan(500);
        assertThat(SEEN).hasSize(asked);
    }

    @Test
    void manyAtOnceAreServedAndTooManyDoNotOpenTheBreaker() throws Exception {
        delay = 400;
        List<String> people = new ArrayList<>();
        for (int i = 0; i < 80; i++) people.add(someone());
        var codes = people.stream().map(person -> http.sendAsync(HttpRequest.newBuilder(
                        URI.create("http://127.0.0.1:" + port + "/api/v1/incidents")).header("Authorization", person)
                        .POST(BodyPublishers.ofString("{}")).build(), BodyHandlers.ofString())).toList().stream()
                .map(answer -> answer.join().statusCode()).toList();
        assertThat(codes).as("60 fit, the rest is told to come back").contains(200, 503);
        assertThat(codes.stream().filter(code -> code == 200).count()).isGreaterThanOrEqualTo(60);
        assertThat(breakers.circuitBreaker("opspilot-api").getState().name()).isEqualTo("CLOSED");
    }

    @Test
    void withoutRedisCallsPassAndTheAlertMetricDrops() throws Exception {
        String person = someone();
        REDIS.getDockerClient().pauseContainerCmd(REDIS.getContainerId()).exec();
        try {
            assertThat(call("GET", "/api/v1/incidents", null, "Authorization", person).statusCode()).isEqualTo(200);
            waitForLimiter(0);
        } finally {
            REDIS.getDockerClient().unpauseContainerCmd(REDIS.getContainerId()).exec();
        }
        waitForLimiter(1);
    }

    private void waitForLimiter(int value) throws InterruptedException {
        for (int i = 0; i < 100 && meters.get("gateway.rate.limiter.up").gauge().value() != value; i++) {
            Thread.sleep(100);
        }
        assertThat(meters.get("gateway.rate.limiter.up").gauge().value()).isEqualTo(value);
    }

    @Test
    void healthMetricsAndLogsLeaveThroughTheirOwnDoors() throws Exception {
        assertThat(call("GET", "/actuator/health", null).body()).as("not on the public port").isEqualTo("the console");
        var health = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + managementPort
                + "/actuator/health/liveness")).build(), BodyHandlers.ofString());
        assertThat(health.body()).contains("UP");
        assertThat(logExport.isRunning()).isTrue();
        org.slf4j.LoggerFactory.getLogger("test").warn("a line for the collector");
        waitFor(LOGS, "a line for the collector");
        waitFor(METRICS, "gateway.rate.limiter.up");
        waitFor(METRICS, "resilience4j.circuitbreaker.state");
    }

    private static void waitFor(List<String> arrived, String text) throws InterruptedException {
        for (int i = 0; i < 80 && arrived.stream().noneMatch(line -> line.contains(text)); i++) {
            Thread.sleep(100);
        }
        assertThat(arrived).anyMatch(line -> line.contains(text));
    }
}
