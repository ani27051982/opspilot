// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.config.ApiErrors;
import com.animesh.opspilot.config.Guards;
import com.animesh.opspilot.config.Guards.Guard;
import com.animesh.opspilot.config.Guards.NotCalledException;
import com.animesh.opspilot.config.HttpClients;
import com.animesh.opspilot.config.LogExport;
import com.animesh.opspilot.config.ServiceIdentity;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.changes.Change;
import com.animesh.opspilot.changes.Change.Approval;
import com.animesh.opspilot.changes.ChangeSteps;
import com.animesh.opspilot.changes.ChangeStore;
import com.animesh.opspilot.changes.Verdict;
import com.animesh.opspilot.incidents.Incident;
import com.animesh.opspilot.incidents.IncidentStore;
import com.animesh.opspilot.incidents.Incidents;
import com.animesh.opspilot.incidents.Timeline;
import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.sandbox.Sandbox;
import com.sun.net.httpserver.HttpExchange;
import com.animesh.opspilot.outbox.Outbox.Waiting;
import com.animesh.opspilot.outbox.OutboxRelay;
import com.animesh.opspilot.overview.Gauges;
import com.sun.net.httpserver.HttpServer;
import io.github.resilience4j.bulkhead.BulkheadRegistry;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.Signature;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.registration.InMemoryClientRegistrationRepository;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.transaction.support.TransactionCallback;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;
import tools.jackson.databind.json.JsonMapper;

class UnitTest {
    private static OpsPilotProperties settings(String url, String registration) {
        OpsPilotProperties.Call call = new OpsPilotProperties.Call(Duration.ofMillis(500), 1, 2, 2, Duration.ofSeconds(30));
        return new OpsPilotProperties(Map.of(), null, new OpsPilotProperties.Agents(false, Duration.ZERO, Duration.ZERO, 3, Duration.ZERO,
                URI.create(url), registration, call, call), null, new OpsPilotProperties.Sandbox(URI.create(url), "AAAA", call, call),
                null, new OpsPilotProperties.Outbox(10, Duration.ofSeconds(60), Duration.ofDays(1)), null);
    }

    @Test
    void aGuardStopsCallsAndCountsOnlyRealFailures() throws Exception {
        OpsPilotProperties.Call call = settings("http://x", "").sandbox().command();
        Guard guard = new Guards(CircuitBreakerRegistry.ofDefaults(), BulkheadRegistry.ofDefaults()).named("x", call);
        CountDownLatch inside = new CountDownLatch(1);
        CountDownLatch leave = new CountDownLatch(1);
        Thread first = Thread.ofVirtual().start(() -> guard.call(() -> {
            inside.countDown();
            try {
                return leave.await(5, java.util.concurrent.TimeUnit.SECONDS);
            } catch (InterruptedException stopped) {
                return false;
            }
        }));
        inside.await();
        assertThatThrownBy(() -> guard.call(() -> 1)).isInstanceOf(NotCalledException.class).hasMessageContaining("full");
        leave.countDown();
        first.join();
        for (int i = 0; i < 5; i++) {
            assertThatThrownBy(() -> guard.call(() -> {
                throw new HttpClientErrorException(org.springframework.http.HttpStatus.NOT_FOUND);
            })).isInstanceOf(HttpClientErrorException.class);
        }
        assertThatThrownBy(() -> guard.call(() -> { // one good and one bad call: half of them failed
            throw new ResourceAccessException("x");
        })).isInstanceOf(ResourceAccessException.class);
        assertThatThrownBy(() -> guard.call(() -> 1)).isInstanceOf(NotCalledException.class).hasMessageContaining("OPEN");
    }

    @Test
    void serviceCallsCarryATokenThatIsFetchedOnce() throws Exception {
        List<String> seen = new CopyOnWriteArrayList<>();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/token", exchange -> {
            seen.add("token " + new String(exchange.getRequestBody().readAllBytes()));
            answer(exchange, 200, "{\"access_token\":\"abc\",\"token_type\":\"Bearer\",\"expires_in\":300}",
                    "application/json");
        });
        server.createContext("/api", exchange -> {
            seen.add("api " + exchange.getRequestHeaders().getFirst("Authorization"));
            answer(exchange, 204, "", "text/plain");
        });
        server.createContext("/refuses", exchange -> answer(exchange, 401, "", "text/plain"));
        server.start();
        try {
            String base = "http://127.0.0.1:" + server.getAddress().getPort();
            ObjectProvider<ClientRegistrationRepository> provider = mock();
            when(provider.getObject()).thenReturn(registrations(base + "/token"));
            RestClient client = new HttpClientsAccess().reading(settings(base, "agent-service"), provider);
            client.get().uri("/api").retrieve().toBodilessEntity();
            client.get().uri("/api").retrieve().toBodilessEntity();
            assertThat(seen).containsExactly("token grant_type=client_credentials", "api Bearer abc", "api Bearer abc");
            RestClient refused = RestClient.builder().baseUrl(base).requestInterceptor(
                    new ServiceIdentity(registrations(base + "/refuses"), "agent-service", Duration.ofMillis(500))).build();
            RestClient notSetUp = RestClient.builder().baseUrl(base).requestInterceptor(new ServiceIdentity(
                    registrations(base + "/token", AuthorizationGrantType.JWT_BEARER), "agent-service",
                    Duration.ofMillis(500))).build();
            for (RestClient without : List.of(refused, notSetUp)) {
                assertThatThrownBy(() -> without.get().uri("/api").retrieve().toBodilessEntity())
                        .as("no sign-in looks like any other failed call").isInstanceOf(ResourceAccessException.class);
            }
        } finally {
            server.stop(0);
        }
    }

    private static class HttpClientsAccess {
        RestClient reading(OpsPilotProperties settings, ObjectProvider<ClientRegistrationRepository> provider) throws Exception {
            var method = HttpClients.class.getDeclaredMethod("readRestClient", RestClient.Builder.class,
                    OpsPilotProperties.class, ObjectProvider.class);
            method.setAccessible(true);
            return (RestClient) method.invoke(new HttpClients(), RestClient.builder(), settings, provider);
        }
    }

    private static ClientRegistrationRepository registrations(String tokenUri) {
        return registrations(tokenUri, AuthorizationGrantType.CLIENT_CREDENTIALS);
    }

    private static ClientRegistrationRepository registrations(String tokenUri, AuthorizationGrantType grant) {
        return new InMemoryClientRegistrationRepository(ClientRegistration.withRegistrationId("agent-service")
                .clientId("opspilot-api").clientSecret("s").authorizationGrantType(grant)
                .tokenUri(tokenUri).build());
    }

    @Test
    void anEventThatKafkaDoesNotTakeWaits() {
        Outbox outbox = mock();
        KafkaTemplate<String, String> kafka = mock();
        Waiting one = new Waiting(UUID.randomUUID(), "t", "k", "{}", 0);
        Waiting two = new Waiting(UUID.randomUUID(), "t", "k2", "{}", 3);
        when(outbox.claim(10, Duration.ofSeconds(60))).thenReturn(List.of(one, two));
        when(kafka.send("t", "k", "{}")).thenThrow(new IllegalStateException("no broker"));
        when(kafka.send("t", "k2", "{}")).thenReturn(CompletableFuture.failedFuture(new IllegalStateException("late")));
        OutboxRelay relay = new OutboxRelay(outbox, kafka, settings("http://x", ""), Clock.systemUTC());
        assertThat(relay.relay()).isZero();
        verify(outbox).failed(one, "java.lang.IllegalStateException: no broker");
        verify(outbox).failed(two, "java.lang.IllegalStateException: late");

        when(outbox.claim(10, Duration.ofSeconds(60))).thenReturn(List.of(one));
        org.mockito.Mockito.doReturn(new CompletableFuture<>()).when(kafka).send("t", "k", "{}");
        Thread.currentThread().interrupt();
        assertThat(relay.relay()).isZero();
        assertThat(Thread.interrupted()).isTrue();
    }

    @Test
    void theGaugesSurviveADatabaseThatIsAway() {
        IncidentStore incidents = mock();
        when(incidents.count(any())).thenThrow(new DataAccessResourceFailureException("away"));
        SimpleMeterRegistry meters = new SimpleMeterRegistry();
        new Gauges(incidents, mock(), mock(), mock(), mock(), mock(), meters, Clock.systemUTC()).refresh();
        assertThat(meters.get("opspilot.incidents.ready").gauge().value()).isZero();
        Investigations agents = mock();
        when(agents.resting()).thenReturn(true);
        SimpleMeterRegistry others = new SimpleMeterRegistry();
        new Gauges(mock(), mock(), agents, mock(), mock(), mock(), others, Clock.systemUTC()).refresh();
        assertThat(others.get("opspilot.agents.resting").gauge().value()).isEqualTo(1);
    }

    @Test
    void problemsWithTheDatabaseAreTemporary() throws Exception {
        var method = ApiErrors.class.getDeclaredMethod("databaseAway", Exception.class);
        method.setAccessible(true);
        var answer = (org.springframework.http.ResponseEntity<?>) method.invoke(new ApiErrors(),
                new DataAccessResourceFailureException("away"));
        assertThat(answer.getStatusCode().value()).isEqualTo(503);
        assertThat(answer.getHeaders().getFirst("Retry-After")).isEqualTo("10");
    }

    @Test
    void missingAlgorithmsAreAnError() {
        try (var digests = mockStatic(MessageDigest.class)) {
            digests.when(() -> MessageDigest.getInstance("SHA-256")).thenThrow(new NoSuchAlgorithmException());
            assertThatThrownBy(() -> AuditTrail.sha256("x")).isInstanceOf(IllegalStateException.class);
        }
    }

    @Test
    void theApplicationStartsSpringAndTheLogExportStops() {
        try (var spring = mockStatic(org.springframework.boot.SpringApplication.class)) {
            OpsPilotApplication.main(new String[] {"x"});
            spring.verify(() -> org.springframework.boot.SpringApplication.run(OpsPilotApplication.class, new String[] {"x"}));
        }
        LogExport export = new LogExport(io.opentelemetry.api.OpenTelemetry.noop());
        export.start();
        export.stop();
        assertThat(export.isRunning()).isFalse();
    }

    @Test
    void withoutAGoodKeyTheServiceDoesNotStart() {
        assertThatThrownBy(() -> new Sandbox(mock(), mock(), new Guards(CircuitBreakerRegistry.ofDefaults(),
                BulkheadRegistry.ofDefaults()), settings("http://x", ""), JsonMapper.builder().build(), Clock.systemUTC()))
                .isInstanceOf(IllegalStateException.class).hasMessageContaining("COMMAND_PRIVATE_KEY");
    }

    @Test
    void aNewCallNeedsTheAlgorithmOfItsSignature() {
        OpsPilotProperties.Call call = new OpsPilotProperties.Call(Duration.ofMillis(500), 1, 2, 2, Duration.ofSeconds(30));
        OpsPilotProperties settings = new OpsPilotProperties(Map.of(), null, null, null, new OpsPilotProperties.Sandbox(
                URI.create("http://127.0.0.1:1"), SandboxStub.privateKey(), call, call), null, null, null);
        Sandbox sandbox = new Sandbox(RestClient.create("http://127.0.0.1:1"), mock(), new Guards(CircuitBreakerRegistry.ofDefaults(),
                BulkheadRegistry.ofDefaults()), settings, JsonMapper.builder().build(), Clock.systemUTC());
        try (var signatures = mockStatic(Signature.class)) {
            signatures.when(() -> Signature.getInstance("Ed25519")).thenThrow(new NoSuchAlgorithmException());
            assertThatThrownBy(() -> sandbox.health("shop")).isInstanceOf(IllegalStateException.class);
        }
    }

    @Test
    void agentsThatAreSwitchedOffLeaveEverythingToPeople() {
        IncidentStore incidents = mock();
        Timeline timeline = mock();
        Incident incident = new Incident(UUID.randomUUID(), 1, "t", "shop", "x", null, null, null, null, null, null, null,
                null, null, null, null, null);
        assertThat(new Investigations(mock(), incidents, timeline, mock(), mock(), mock(), settings("http://x", ""),
                Clock.systemUTC()).start(incident, "system")).isFalse();
        verify(timeline).add(incident.id(), Timeline.Kind.SYSTEM, "agents",
                "The agents are switched off, so a person has to look into this");
    }

    @Test
    void theOneWhoAskedNeverCounts() throws Exception {
        Change change = change(2);
        var enough = Change.class.getDeclaredMethod("approvedBy", List.class);
        enough.setAccessible(true);
        Approval own = new Approval("ravi", "ravi", true, null, Instant.EPOCH);
        Approval no = new Approval("omar", "omar", false, null, Instant.EPOCH);
        Approval anna = new Approval("anna", "anna", true, null, Instant.EPOCH);
        assertThat(enough.invoke(change, List.of(own, no, anna))).isEqualTo(false);
        assertThat(enough.invoke(change, List.of(anna, new Approval("nora", "nora", true, null, Instant.EPOCH)))).isEqualTo(true);
    }

    private static Change change(int approvals) {
        return new Change(UUID.randomUUID(), 1, "t", UUID.randomUUID(), "shop", null, "{}", null, "x", "ravi", "ravi", false,
                Change.Status.APPROVED, null, approvals, null, null, Change.CommandStatus.NONE, null, null, null, null, null, null);
    }

    @Test
    void ofTwoReplicasOnlyOneSendsTheCommand() {
        ChangeStore changes = mock();
        Sandbox sandbox = mock();
        Change change = change(1);
        when(changes.get(change.id())).thenReturn(change); // and markSent says that somebody else was faster
        ChangeSteps steps = new ChangeSteps(changes, mock(), mock(), mock(), sandbox, mock(), mock(), mock(), mock(), mock(), mock(),
                mock(), mock(), mock(), Clock.systemUTC());
        assertThat(steps.command(change.id().toString()).way()).isEqualTo(Verdict.Way.AWAY);
        verifyNoInteractions(sandbox);
    }

    @Test
    void withoutRedisTheDatabaseLooksForRepeats() throws Exception {
        LettuceConnectionFactory nobody = new LettuceConnectionFactory("127.0.0.1", 1);
        nobody.afterPropertiesSet();
        nobody.start();
        var type = Class.forName("com.animesh.opspilot.alerts.Remembered").getDeclaredConstructor(StringRedisTemplate.class);
        type.setAccessible(true);
        Object remembered = type.newInstance(new StringRedisTemplate(nobody));
        var add = remembered.getClass().getDeclaredMethod("add", String.class, String.class, UUID.class, String.class);
        add.setAccessible(true);
        add.invoke(remembered, "s", "k", null, "h");
        var find = remembered.getClass().getDeclaredMethod("find", String.class, String.class);
        find.setAccessible(true);
        assertThat(find.invoke(remembered, "s", "k")).isEqualTo(Optional.empty());
    }

    @Test
    void anIncidentThatWakesUpAtTheLastMomentStaysOpen() {
        IncidentStore incidents = mock();
        ChangeStore changes = mock();
        TransactionTemplate transaction = mock();
        UUID id = UUID.randomUUID();
        when(incidents.quietBefore(any())).thenReturn(List.of(id));
        when(transaction.execute(any())).thenAnswer(call -> call.<TransactionCallback<?>>getArgument(0).doInTransaction(null));
        Incidents service = new Incidents(incidents, changes, mock(), mock(), mock(), mock(), transaction,
                new OpsPilotProperties(null, new OpsPilotProperties.Alerts(Duration.ZERO, Duration.ZERO, Duration.ZERO, Duration.ZERO), null, null,
                        null, null, null, null), Clock.systemUTC());
        for (Object[] now : new Object[][] {{Incident.Status.CLOSED, Instant.EPOCH, false}, {Incident.Status.READY, null, false},
                {Incident.Status.READY, Instant.EPOCH, true}}) {
            when(incidents.lock(id)).thenReturn(new Incident(id, 1, "t", "shop", "x", null, (Incident.Status) now[0], null, null,
                    null, null, null, null, (Instant) now[1], null, null, null));
            when(changes.active(id)).thenReturn((Boolean) now[2]);
            assertThat(service.closeQuiet()).isZero();
        }
    }

    @Test
    void onlyCallersAreResolved() throws Exception {
        var resolver = new com.animesh.opspilot.security.CallerResolver();
        assertThat(resolver.supportsParameter(new org.springframework.core.MethodParameter(
                String.class.getMethod("concat", String.class), 0))).isFalse();
    }

    private static void answer(HttpExchange exchange, int status, String body, String type) throws IOException {
        exchange.getResponseHeaders().add("Content-Type", type);
        exchange.sendResponseHeaders(status, body.isEmpty() ? -1 : body.length());
        try (exchange) {
            exchange.getResponseBody().write(body.getBytes());
        }
    }
}
