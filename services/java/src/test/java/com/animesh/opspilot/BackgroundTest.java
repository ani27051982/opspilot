// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;

import com.animesh.opspilot.config.LogExport;
import com.sun.net.httpserver.HttpServer;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;
import org.springframework.test.context.TestPropertySource;

/** With everything on that runs by the clock, incidents end by themselves, and log lines find their way. */
@TestPropertySource(properties = {"opspilot.background=true", "opspilot.agents.look-after=PT20S",
        "opspilot.every.relay=PT0.1S", "opspilot.every.deadline=PT0.2S",
        "opspilot.every.sweep=PT0.2S", "opspilot.every.archive=PT0.2S", "opspilot.every.quiet=PT0.2S",
        "opspilot.every.gauges=PT0.2S", "opspilot.every.clean-up=PT0.2S",
        "management.logging.export.otlp.enabled=true", "management.otlp.metrics.export.enabled=true",
        "management.otlp.metrics.export.step=1s",
        "management.opentelemetry.logging.export.schedule-delay=PT0.2S"})
class BackgroundTest extends Platform {
    private static final List<String> LOGS = new CopyOnWriteArrayList<>();
    private static final List<String> METRICS = new CopyOnWriteArrayList<>();
    private static final HttpServer COLLECTOR = collector();
    @Autowired
    private MeterRegistry meters;
    @Autowired
    private LogExport logs;
    @Autowired
    private ThreadPoolTaskScheduler timers;

    private static HttpServer collector() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            Map.of("/v1/logs", LOGS, "/v1/metrics", METRICS).forEach((path, kept) -> server.createContext(path, exchange -> {
                kept.add(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                exchange.sendResponseHeaders(200, -1);
                exchange.close();
            }));
            server.start();
            return server;
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }

    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "background");
        registry.add("spring.kafka.consumer.group-id", () -> "background-test");
        registry.add("management.otlp.metrics.export.url",
                () -> "http://127.0.0.1:" + COLLECTOR.getAddress().getPort() + "/v1/metrics");
        registry.add("management.opentelemetry.logging.export.otlp.endpoint",
                () -> "http://127.0.0.1:" + COLLECTOR.getAddress().getPort() + "/v1/logs");
    }

    @Test
    void oneTimerThatWaitsDoesNotStopTheOthers() throws Exception {
        CountDownLatch away = new CountDownLatch(1);
        try {
            for (int stuck = 0; stuck < 6; stuck++) {
                timers.submit(() -> away.await(20, TimeUnit.SECONDS));
            }
            timers.submit(() -> { }).get(10, TimeUnit.SECONDS);
        } finally {
            away.countDown();
        }
    }

    private long runsOf(UUID incident) {
        return sql.sql("SELECT count(*) FROM investigation WHERE incident_id = ?").param(incident).query(Long.class).single();
    }

    private void everythingIsSent() throws Exception {
        eventually(() -> sql.sql("SELECT count(*) FROM outbox_event WHERE status = 'PENDING'").query(Long.class).single() == 0);
    }

    @Test
    void theClockEndsInvestigationsAndClosesQuietIncidents() throws Exception {
        Instant since = clock.instant();
        UUID id = fires("shop", "HighErrorRate", since);
        assertThat(runsOf(id)).isZero();
        fires("shop", "SlowResponses", since);
        clock.ahead(Duration.ofSeconds(21));
        eventually(() -> runsOf(id) == 1);
        assertThat(sql.sql("SELECT payload FROM outbox_event WHERE event_type = 'incident.investigate' AND event_key = ?")
                .param(id.toString()).query(String.class).single()).contains("HighErrorRate").contains("SlowResponses");
        ends("shop", "SlowResponses", since);
        everythingIsSent();
        clock.ahead(Duration.ofMinutes(4));
        eventually(() -> stateOf(id).equals("NEEDS_PERSON"));
        eventually(() -> meters.get("opspilot.incidents.need.person").gauge().value() == 1);
        ends("shop", "HighErrorRate", since);
        clock.ahead(Duration.ofMinutes(30));
        eventually(() -> stateOf(id).equals("CLOSED"));
        clock.ahead(Duration.ZERO);
        eventually(() -> METRICS.stream().anyMatch(body -> body.contains("opspilot.incidents.need.person")
                && body.contains("resilience4j.circuitbreaker.state") && body.contains("opspilot.dead.letters")));
    }

    @Test
    void nobodyWaitsForAgentsThatRest() throws Exception {
        for (int n = 1; !investigations.resting(); n++) {
            UUID id = fires("b" + n, "HighErrorRate");
            clock.ahead(Duration.ofSeconds(21L * n));
            eventually(() -> runsOf(id) == 1);
            investigations.failed(run(id), "no model");
        }
        assertThat(stateOf(fires("elsewhere", "HighErrorRate"))).isEqualTo("NEEDS_PERSON");
        everythingIsSent(); // before the clock goes back
    }

    @Test
    void logLinesReachTheCollector() throws Exception {
        assertThat(logs.isRunning()).isTrue();
        LoggerFactory.getLogger(BackgroundTest.class).warn("a line for the collector");
        eventually(() -> LOGS.stream().anyMatch(body -> body.contains("a line for the collector")));
    }
}
