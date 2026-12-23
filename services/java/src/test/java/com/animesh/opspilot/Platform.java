// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.animesh.opspilot.changes.ChangeRunner;
import com.animesh.opspilot.incidents.Incidents;
import com.animesh.opspilot.investigations.Investigations;
import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import java.io.IOException;
import java.sql.SQLException;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import java.util.stream.Stream;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.context.annotation.Primary;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.kafka.test.context.EmbeddedKafka;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.request.RequestPostProcessor;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;
import org.testcontainers.containers.GenericContainer;
import tools.jackson.databind.JsonNode;

/**
 * The running service with a real PostgreSQL, a real Redis and a real Kafka broker. The policy, the
 * sandbox and the agent service are small HTTP servers. What runs by the clock is off, so each test says
 * what happens when; every test uses its own company, so none sees the data of another.
 */
@SpringBootTest(properties = {"spring.kafka.bootstrap-servers=${spring.embedded.kafka.brokers}",
        "opspilot.background=false", "opspilot.agents.look-after=PT0S",
        "opspilot.policy.call.minimum-calls=1000", "opspilot.policy.call.window=1000",
        "opspilot.sandbox.simulate.timeout=1s", "opspilot.sandbox.simulate.minimum-calls=1000",
        "opspilot.sandbox.simulate.window=1000", "opspilot.sandbox.command.timeout=1s",
        "opspilot.sandbox.command.minimum-calls=1000", "opspilot.sandbox.command.window=1000",
        "opspilot.agents.read.minimum-calls=1000", "opspilot.agents.read.window=1000",
        "opspilot.agents.report.minimum-calls=1000", "opspilot.agents.report.window=1000",
        "opspilot.changes.retries=PT0.05S,PT0.05S", "opspilot.changes.settle=PT0.05S",
        "opspilot.changes.check-every=PT0.02S", "opspilot.changes.look-again=PT0.3S"})
@EmbeddedKafka(partitions = 1, topics = {"opspilot.incidents", "opspilot.changes", "opspilot.catalog",
        "opspilot.investigations", "opspilot.dead-letter"})
@Import(Platform.Clocks.class)
abstract class Platform {
    private static final EmbeddedPostgres POSTGRES = startPostgres();
    @SuppressWarnings("resource")
    private static final GenericContainer<?> REDIS = new GenericContainer<>("redis:8-alpine").withExposedPorts(6379);
    static final PolicyStub POLICY = new PolicyStub();
    static final SandboxStub SANDBOX = new SandboxStub();
    static final AgentStub AGENTS = new AgentStub();
    static final String SECRET = "a-secret-of-the-tests";
    private static final int SOURCES = 120;
    private static final AtomicInteger COMPANIES = new AtomicInteger();
    private static final AtomicInteger KEYS = new AtomicInteger();

    static {
        REDIS.start();
    }

    @Autowired
    WebApplicationContext context;
    @Autowired
    JdbcClient sql;
    @Autowired
    Incidents incidents;
    @Autowired
    Investigations investigations;
    @Autowired
    ChangeRunner changes;
    @Autowired
    MovableClock clock;
    MockMvc mvc;
    String company;

    @TestConfiguration
    static class Clocks {
        @Bean
        @Primary
        MovableClock movableClock() {
            return new MovableClock();
        }
    }

    private static EmbeddedPostgres startPostgres() {
        try {
            return EmbeddedPostgres.start();
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }

    static void database(DynamicPropertyRegistry registry, String name) {
        try (var connection = POSTGRES.getPostgresDatabase().getConnection();
                var statement = connection.createStatement()) {
            statement.execute("CREATE DATABASE " + name);
        } catch (SQLException error) {
            throw new IllegalStateException(error);
        }
        registry.add("spring.datasource.url", () -> POSTGRES.getJdbcUrl("postgres", name));
    }

    @DynamicPropertySource
    static void addresses(DynamicPropertyRegistry registry) {
        registry.add("spring.datasource.username", () -> "postgres");
        registry.add("spring.datasource.password", () -> "postgres");
        registry.add("spring.data.redis.url", () -> "redis://" + REDIS.getHost() + ":" + REDIS.getMappedPort(6379));
        registry.add("opspilot.policy.base-url", POLICY.web::url);
        registry.add("opspilot.sandbox.base-url", SANDBOX.web::url);
        registry.add("opspilot.sandbox.signing-key", SandboxStub::privateKey);
        registry.add("opspilot.agents.base-url", AGENTS.web::url);
        for (int i = 1; i <= SOURCES; i++) {
            String name = "company-" + i;
            registry.add("opspilot.sources." + name + ".tenant", () -> name);
            registry.add("opspilot.sources." + name + ".secret", () -> SECRET);
        }
    }

    @BeforeEach
    void start() {
        mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
        company = "company-" + COMPANIES.incrementAndGet();
        clock.ahead(Duration.ZERO);
    }

    @AfterEach
    void repair() {
        POLICY.reset();
        SANDBOX.reset();
        AGENTS.web.broken = 0;
        // A test that broke the agents must not leave them resting for the next one.
        sql.sql("DELETE FROM investigation_step").update();
        sql.sql("DELETE FROM investigation").update();
        clock.ahead(Duration.ZERO);
    }

    RequestPostProcessor as(String person, String... roles) {
        return jwt().jwt(token -> token.subject(person).claim("tenant", company)).authorities(
                Stream.of(roles).map(role -> new SimpleGrantedAuthority("ROLE_" + role)).toArray(SimpleGrantedAuthority[]::new));
    }

    RequestPostProcessor ravi() {
        return as("ravi", "VIEWER", "RESPONDER");
    }

    RequestPostProcessor anna() {
        return as("anna", "VIEWER", "APPROVER");
    }

    static String key(String kind) {
        return kind + "-" + String.format("%06d", KEYS.incrementAndGet());
    }

    /** What the monitoring sends, with its signature. */
    ResultActions signed(String path, String key, Object content) throws Exception {
        String body = Web.JSON.writeValueAsString(content);
        String at = Long.toString(clock.instant().getEpochSecond());
        return mvc.perform(post(path).header("X-Source", company).header("X-Signed-At", at)
                .header("X-Signature", Web.hmac(SECRET, at + "." + path + "." + body)).header("Idempotency-Key", key)
                .contentType(MediaType.APPLICATION_JSON).content(body));
    }

    void service(String name, int tier, String... calls) throws Exception {
        signed("/api/v1/service-events", key("service"), Map.of("name", name, "team", "Team " + name, "tier", tier,
                "language", "Go", "dependsOn", java.util.List.of(calls))).andExpect(status().isAccepted());
    }

    static Map<String, Object> alert(String service, String name, String state, Instant since) {
        return Map.of("service", service, "name", name, "severity", "CRITICAL", "status", state,
                "summary", "8% of the requests fail", "value", 0.08, "limit", 0.02, "startedAt", since.toString());
    }

    UUID fires(String service, String name) throws Exception {
        return fires(service, name, clock.instant());
    }

    UUID fires(String service, String name, Instant since) throws Exception {
        return UUID.fromString(json(signed("/api/v1/alerts", key("alert"), alert(service, name, "FIRING", since))
                .andExpect(status().isAccepted())).get("incidentId").asString());
    }

    void ends(String service, String name, Instant since) throws Exception {
        signed("/api/v1/alerts", key("alert"), alert(service, name, "RESOLVED", since)).andExpect(status().isAccepted());
    }

    ResultActions postAs(RequestPostProcessor who, String path, Object body) throws Exception {
        return mvc.perform(post(path).with(who).contentType(MediaType.APPLICATION_JSON)
                .content(Web.JSON.writeValueAsString(body)));
    }

    ResultActions putAs(RequestPostProcessor who, String path, Object body) throws Exception {
        return mvc.perform(put(path).with(who).contentType(MediaType.APPLICATION_JSON)
                .content(Web.JSON.writeValueAsString(body)));
    }

    JsonNode read(RequestPostProcessor who, String path) throws Exception {
        return json(mvc.perform(get(path).with(who)).andExpect(status().isOk()));
    }

    static JsonNode json(ResultActions answer) throws Exception {
        return Web.JSON.readTree(answer.andReturn().getResponse().getContentAsString());
    }

    JsonNode incident(UUID id) throws Exception {
        return read(ravi(), "/api/v1/incidents/" + id);
    }

    String stateOf(UUID incident) {
        return sql.sql("SELECT status FROM incident WHERE id = ?").param(incident).query(String.class).single();
    }

    /** The number of the investigation that runs for an incident. */
    UUID run(UUID incident) {
        return sql.sql("SELECT run_id FROM investigation WHERE incident_id = ? AND status = 'RUNNING'").param(incident)
                .query(UUID.class).single();
    }

    static Map<String, Object> result(String status, String service) {
        return Map.of("status", status, "severity", "SEV1", "summary", "8% fail", "story", "It began with v2",
                "rootService", service, "rootCause", "BAD_DEPLOY", "rootCauseTitle", "A deployment made it worse",
                "confidence", 0.95, "modelCalls", 6, "proposal", Map.of("action", "ROLLBACK", "service", service,
                        "parameters", Map.of(), "risk", "LOW", "reason", "Use ROLLBACK"));
    }

    static void eventually(BooleanSupplier check) throws InterruptedException {
        for (int i = 0; i < 300 && !check.getAsBoolean(); i++) {
            Thread.sleep(50);
        }
        assertThat(check.getAsBoolean()).isTrue();
    }

    long auditCount(String action) {
        return sql.sql("SELECT count(*) FROM audit_entry WHERE tenant = ? AND action = ?").params(company, action)
                .query(Long.class).single();
    }
}
