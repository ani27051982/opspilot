// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.animesh.opspilot.alerts.Alerts;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.stream.IntStream;
import javax.sql.DataSource;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** From a signed alert to an incident, and why a storm opens only one. */
class AlertTest extends Platform {
    @Autowired
    private DataSource database;

    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "alerts");
    }

    private long count(String table) {
        return sql.sql("SELECT count(*) FROM " + table + " WHERE tenant = ?").param(company).query(Long.class).single();
    }

    @Test
    void anAlertOpensAnIncidentAndSendsItToTheAgents() throws Exception {
        service("shop", 1);
        UUID id = fires("shop", "HighErrorRate");
        var seen = incident(id);
        assertThat(seen.at("/incident/severity").asString()).isEqualTo("SEV1");
        assertThat(seen.at("/incident/status").asString()).isEqualTo("INVESTIGATING");
        assertThat(seen.at("/incident/number").asString()).startsWith("INC-");
        assertThat(seen.at("/alerts/0/status").asString()).isEqualTo("FIRING");
        assertThat(seen.at("/timeline/0/text").asString()).isEqualTo("shop: HighErrorRate. 8% of the requests fail");
        assertThat(seen.at("/investigations/0/status").asString()).isEqualTo("RUNNING");
        String told = sql.sql("SELECT payload FROM outbox_event WHERE event_type = 'incident.investigate' AND event_key = ?")
                .param(id.toString()).query(String.class).single();
        var data = Web.JSON.readTree(told).get("data");
        assertThat(data.get("runId").asString()).isEqualTo(run(id).toString());
        assertThat(data.at("/incident/alerts/0/name").asString()).isEqualTo("HighErrorRate");
        assertThat(auditCount("incident.opened")).isEqualTo(1);
    }

    @Test
    void aStormOfRepeatsStaysOneIncident() throws Exception {
        Instant since = clock.instant();
        try (var people = Executors.newFixedThreadPool(16)) {
            List<Callable<UUID>> storm = IntStream.range(0, 60)
                    .<Callable<UUID>>mapToObj(i -> () -> fires("shop", i % 2 == 0 ? "HighErrorRate" : "SlowResponses", since)).toList();
            var ids = people.invokeAll(storm).stream().map(answer -> answer.resultNow()).distinct().toList();
            assertThat(ids).hasSize(1);
        }
        assertThat(count("incident")).isEqualTo(1);
        assertThat(count("alert")).isEqualTo(2);
        assertThat(count("investigation")).isEqualTo(1);
    }

    @Test
    void aStormThatHasToWaitLeavesTheDatabaseToPeople() throws Exception {
        try (var senders = Executors.newFixedThreadPool(40); var other = database.getConnection()) {
            other.setAutoCommit(false);
            try (var lock = other.prepareStatement("SELECT pg_advisory_xact_lock(hashtextextended('alerts:' || ?, 0))")) {
                lock.setString(1, company);
                lock.execute();
            }
            var answers = IntStream.range(0, 40).mapToObj(i -> senders.submit(() -> signed("/api/v1/alerts", key("alert"),
                    alert("shop-" + i, "HighErrorRate", "FIRING", clock.instant())).andReturn().getResponse().getStatus())).toList();
            Thread.sleep(500);
            Instant asked = Instant.now();
            mvc.perform(get("/api/v1/incidents").with(ravi())).andExpect(status().isOk());
            assertThat(Duration.between(asked, Instant.now())).as("a connection was free").isLessThan(Duration.ofSeconds(2));
            Thread.sleep(3000);
            other.rollback();
            List<Integer> told = new ArrayList<>();
            for (var answer : answers) {
                told.add(answer.get());
            }
            assertThat(told).containsOnly(202, 503);
            assertThat(told.stream().filter(code -> code == 503)).as("the others come again").hasSize(34);
        }
        assertThat(count("alert")).isEqualTo(6);
    }

    @Test
    void theSameKeyIsAnsweredFromMemoryAndFitsOneAlertOnly() throws Exception {
        String key = key("alert");
        Map<String, Object> body = alert("shop", "HighErrorRate", "FIRING", clock.instant());
        signed("/api/v1/alerts", key, body).andExpect(jsonPath("$.repeated").value(false));
        signed("/api/v1/alerts", key, body).andExpect(status().isAccepted()).andExpect(jsonPath("$.repeated").value(true));
        Map<String, Object> other = new HashMap<>(body);
        other.put("value", 0.5);
        signed("/api/v1/alerts", key, other).andExpect(status().isConflict());
        // An end that nobody waits for is remembered as well.
        String end = key("alert");
        Map<String, Object> over = alert("users", "HighCpu", "RESOLVED", clock.instant());
        signed("/api/v1/alerts", end, over).andExpect(jsonPath("$.incidentId").doesNotExist());
        signed("/api/v1/alerts", end, over).andExpect(jsonPath("$.incidentId").doesNotExist())
                .andExpect(jsonPath("$.repeated").value(true));
        assertThat(count("incident")).isEqualTo(1);
    }

    @Test
    void connectedServicesShareAnIncidentWhileItIsYoung() throws Exception {
        service("edge", 1, "shop");
        service("shop", 2, "db");
        service("db", 2);
        service("far-away", 3);
        Map<String, Object> small = new HashMap<>(alert("db", "HighCpu", "FIRING", clock.instant()));
        small.put("severity", "WARNING");
        UUID id = UUID.fromString(json(signed("/api/v1/alerts", key("alert"), small)).get("incidentId").asString());
        assertThat(incident(id).at("/incident/severity").asString()).isEqualTo("SEV3");
        assertThat(fires("edge", "SlowResponses")).isEqualTo(id);
        assertThat(incident(id).at("/incident/severity").asString()).as("the worst one counts").isEqualTo("SEV1");
        small.put("service", "shop");
        assertThat(UUID.fromString(json(signed("/api/v1/alerts", key("alert"), small)).get("incidentId").asString())).isEqualTo(id);
        assertThat(incident(id).at("/incident/severity").asString()).isEqualTo("SEV1");
        assertThat(fires("far-away", "SlowResponses")).isNotEqualTo(id);
        clock.ahead(Duration.ofMinutes(11));
        assertThat(fires("edge", "HighErrorRate")).as("it is about edge as well by now").isEqualTo(id);
        service("late", 2, "db");
        assertThat(fires("late", "HighErrorRate")).as("too late to be the same trouble").isNotEqualTo(id);
        small.put("service", "nobody-knows-it");
        small.put("severity", "INFO");
        UUID unknown = UUID.fromString(json(signed("/api/v1/alerts", key("alert"), small)).get("incidentId").asString());
        assertThat(incident(unknown).at("/incident/severity").asString()).isEqualTo("SEV4");
    }

    @Test
    void aRepeatWithinSecondsWritesNothing() throws Exception {
        Instant since = clock.instant();
        UUID id = fires("shop", "HighErrorRate", since);
        String seen = "SELECT last_seen::text FROM alert WHERE incident_id = ? AND name = 'HighErrorRate'";
        String first = sql.sql(seen).param(id).query(String.class).single();
        assertThat(fires("shop", "HighErrorRate", since)).isEqualTo(id);
        assertThat(sql.sql(seen).param(id).query(String.class).single()).isEqualTo(first);
        clock.ahead(Duration.ofSeconds(11));
        assertThat(fires("shop", "HighErrorRate", since)).isEqualTo(id);
        assertThat(sql.sql(seen).param(id).query(String.class).single()).isNotEqualTo(first);
    }

    @Test
    void anAlertThatItsSourceForgetsCountsAsOver(@Autowired Alerts alerts) throws Exception {
        clock.ahead(Duration.ofDays(1));
        alerts.endSilent(); // whatever other tests left behind
        clock.ahead(Duration.ZERO);
        UUID id = fires("shop", "HighErrorRate", clock.instant());
        clock.ahead(Duration.ofMinutes(14));
        assertThat(alerts.endSilent()).as("it may still come again").isZero();
        fires("shop", "HighErrorRate", clock.instant());
        clock.ahead(Duration.ofMinutes(20));
        assertThat(alerts.endSilent()).isZero();
        clock.ahead(Duration.ofMinutes(30));
        assertThat(alerts.endSilent()).isEqualTo(1);
        assertThat(incident(id).get("quietSince").isNull()).isFalse();
        assertThat(incident(id).get("timeline").toString()).contains("was not repeated for 15 minutes");
        assertThat(alerts.endSilent()).isZero();
    }

    @Test
    void whenAllAlertsEndTheIncidentIsQuietAndThenCloses() throws Exception {
        Instant since = clock.instant();
        UUID id = fires("shop", "HighErrorRate", since);
        fires("shop", "SlowResponses", since);
        investigations.failed(run(id), "x");
        ends("shop", "HighErrorRate", since);
        assertThat(incident(id).get("quietSince").isNull()).isTrue();
        ends("shop", "SlowResponses", since);
        assertThat(incident(id).get("quietSince").isNull()).isFalse();
        assertThat(fires("shop", "HighErrorRate", since)).as("an old message that comes late").isEqualTo(id);
        clock.ahead(Duration.ofMinutes(5));
        assertThat(incidents.closeQuiet()).isZero();
        assertThat(fires("shop", "HighErrorRate", clock.instant())).as("it comes back").isEqualTo(id);
        assertThat(incident(id).get("quietSince").isNull()).isTrue();
        ends("shop", "HighErrorRate", clock.instant());
        clock.ahead(Duration.ofMinutes(25));
        assertThat(incidents.closeQuiet()).isEqualTo(1);
        var closed = incident(id);
        assertThat(closed.at("/incident/outcome").asString()).isEqualTo("RECOVERED");
        assertThat(closed.get("closedBy").asString()).isEqualTo("system");
        String told = sql.sql("SELECT payload FROM outbox_event WHERE event_type = 'incident.closed' AND event_key = ?")
                .param(id.toString()).query(String.class).single();
        assertThat(Web.JSON.readTree(told).at("/data/minutesOpen").asInt()).isEqualTo(25);
        assertThat(Web.JSON.readTree(told).at("/data/alerts").asInt()).isEqualTo(3);
        assertThat(fires("shop", "HighErrorRate", clock.instant())).isNotEqualTo(id);
    }

    @Test
    void onlyASourceWithItsSecretMaySendAlerts() throws Exception {
        String body = Web.JSON.writeValueAsString(alert("shop", "HighErrorRate", "FIRING", Instant.now()));
        String now = Long.toString(Instant.now().getEpochSecond());
        String old = Long.toString(Instant.now().minusSeconds(600).getEpochSecond());
        String good = Web.hmac(SECRET, now + "./api/v1/alerts." + body);
        for (String[] wrong : new String[][] {{company, now, "wrong"}, {"nobody", now, good}, {company, "soon", good},
                {company, null, good}, {company, now, null}, {company, old, Web.hmac(SECRET, old + "./api/v1/alerts." + body)},
                {company, now, Web.hmac(SECRET, now + "./api/v1/service-events." + body)}}) {
            var request = post("/api/v1/alerts").header("X-Source", wrong[0]).header("Idempotency-Key", "12345678")
                    .contentType(MediaType.APPLICATION_JSON).content(body);
            if (wrong[1] != null) {
                request.header("X-Signed-At", wrong[1]);
            }
            if (wrong[2] != null) {
                request.header("X-Signature", wrong[2]);
            }
            mvc.perform(request).andExpect(status().isUnauthorized());
        }
        postAs(as("ravi", "VIEWER", "RESPONDER", "PLATFORM_ADMIN"), "/api/v1/alerts", Map.of()).andExpect(status().isForbidden());
        mvc.perform(post("/api/v1/alerts").header("X-Source", company).content("x".repeat(70_000)))
                .andExpect(status().isPayloadTooLarge());
        // The signature lets a system send events and nothing else.
        String at = Long.toString(Instant.now().getEpochSecond());
        mvc.perform(get("/api/v1/incidents").header("X-Source", company).header("X-Signed-At", at)
                .header("X-Signature", Web.hmac(SECRET, at + "./api/v1/incidents."))).andExpect(status().isForbidden());
        assertThat(count("incident")).isZero();
    }

    @Test
    void whatIsMissingIsNamed() throws Exception {
        signed("/api/v1/alerts", "short", alert("shop", "x", "FIRING", Instant.now())).andExpect(status().isBadRequest());
        Map<String, Object> empty = new HashMap<>(alert("shop", "x", "FIRING", Instant.now()));
        empty.remove("startedAt");
        signed("/api/v1/alerts", key("alert"), empty).andExpect(status().isBadRequest());
        signed("/api/v1/alerts", key("alert"), Map.of("status", "DANCING")).andExpect(status().isBadRequest());
    }
}
