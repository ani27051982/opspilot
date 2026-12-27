// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.outbox.OutboxRelay;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** What the agents and the people do with an incident. */
class IncidentTest extends Platform {
    @Autowired
    private KafkaTemplate<String, String> kafka;
    @Autowired
    private OutboxRelay relay;

    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "incidents");
        registry.add("spring.kafka.consumer.group-id", () -> "incidents-test");
    }

    private void tell(Object message) {
        kafka.send("opspilot.investigations", "k", message instanceof String text ? text : Web.JSON.writeValueAsString(message));
    }

    @Test
    void theAgentsReportStepByStepAndThenTheirResult() throws Exception {
        service("shop", 1, "db");
        service("db", 1);
        UUID id = fires("shop", "HighErrorRate");
        UUID run = run(id);
        assertThat(relay.relay()).isPositive();
        Map<String, Object> step = Map.of("agent", "triage", "summary", "8% fail", "evidence", List.of("E1"), "at", "2026-12-09T12:00:00Z");
        tell(Map.of("runId", run, "kind", "step", "step", step));
        tell(Map.of("runId", run, "kind", "step", "step", step)); // Kafka may bring it twice
        tell(Map.of("runId", UUID.randomUUID(), "kind", "step", "step", step));
        tell(Map.of("runId", run, "kind", "result", "result", result("DONE", "db")));
        eventually(() -> stateOf(id).equals("READY"));
        var seen = incident(id);
        assertThat(seen.at("/investigations/0/steps")).hasSize(1);
        assertThat(seen.at("/investigations/0/result/proposal/action").asString()).isEqualTo("ROLLBACK");
        assertThat(seen.at("/incident/rootService").asString()).isEqualTo("db");
        assertThat(seen.at("/incident/rootCause").asString()).isEqualTo("BAD_DEPLOY");
        assertThat(seen.at("/timeline/1/text").asString())
                .isEqualTo("A deployment made it worse (95% sure). They propose a change");
        assertThat(auditCount("incident.investigated")).isEqualTo(1);
        postAs(ravi(), "/api/v1/incidents/" + id + "/investigations", Map.of()).andExpect(status().isAccepted());
        investigations.failed(run(id), "x");
        var runs = read(ravi(), "/api/v1/agent-runs");
        assertThat(runs.get(0).get("status").asString()).isEqualTo("FAILED");
        var done = runs.get(1);
        assertThat(done.get("modelCalls").asInt()).isEqualTo(6);
        assertThat(done.get("confidence").asDouble()).isEqualTo(0.95);
        clock.ahead(Duration.ofMinutes(20));
        assertThat(fires("db", "HighCpu")).as("the root of it belongs to it").isEqualTo(id);
    }

    @Test
    void aMessageThatCannotBeUsedDoesNotHoldUpTheOthers() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        UUID run = run(id);
        for (Object wrong : List.of("{", Map.of("runId", run), Map.of("kind", "failed"), Map.of("runId", run, "kind", "result"),
                Map.of("runId", run, "kind", "step", "step", Map.of("at", "noon")),
                Map.of("runId", run, "kind", "result", "result", Map.of("status", "SURE")),
                Map.of("runId", run, "kind", "result", "result", Map.of()),
                Map.of("runId", run, "kind", "result", "result", Map.of("status", "DONE", "severity", "BAD")),
                Map.of("runId", run, "kind", "step", "step", Map.of("at", "2026-12-09T12:00:00Z", "summary", "a log line with \0")))) {
            tell(wrong);
        }
        tell(Map.of("runId", run, "kind", "failed", "reason", "the model rests"));
        eventually(() -> stateOf(id).equals("NEEDS_PERSON"));
        assertThat(incident(id).at("/timeline/1/text").asString()).isEqualTo("The agents could not finish: the model rests");
    }

    @Test
    void withoutAnAnswerAPersonTakesOverAndALateAnswerDecidesNothing() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        UUID run = run(id);
        assertThat(investigations.expire()).isZero();
        clock.ahead(Duration.ofMinutes(4));
        assertThat(investigations.expire()).isEqualTo(1);
        assertThat(stateOf(id)).isEqualTo("NEEDS_PERSON");
        investigations.finished(run, Web.JSON.valueToTree(result("DONE", "shop")));
        investigations.failed(run, "x");
        var seen = incident(id);
        assertThat(stateOf(id)).isEqualTo("NEEDS_PERSON");
        assertThat(seen.at("/investigations/0/status").asString()).isEqualTo("TIMED_OUT");
        assertThat(seen.at("/investigations/0/result/status").asString()).as("still worth reading").isEqualTo("DONE");
        assertThat(seen.at("/timeline/1/text").asString()).isEqualTo("The agents gave no answer in time");
    }

    @Test
    void afterThreeFailuresTheAgentsRestAndThenOneIncidentTriesThem() throws Exception {
        for (String service : List.of("a1", "a2", "a3")) {
            assertThat(investigations.resting()).isFalse();
            investigations.failed(run(fires(service, "HighErrorRate")), "no model");
        }
        assertThat(investigations.resting()).isTrue();
        assertThat(read(ravi(), "/api/v1/overview").get("agentsAnswer").asBoolean()).isFalse();
        UUID alone = fires("a4", "HighErrorRate");
        assertThat(stateOf(alone)).isEqualTo("NEEDS_PERSON");
        assertThat(incident(alone).at("/timeline/1/text").asString()).startsWith("The agents do not answer at the moment");
        postAs(ravi(), "/api/v1/incidents/" + alone + "/investigations", Map.of()).andExpect(status().isServiceUnavailable());
        clock.ahead(Duration.ofSeconds(61));
        UUID tries = fires("a5", "HighErrorRate");
        assertThat(stateOf(tries)).isEqualTo("INVESTIGATING");
        assertThat(stateOf(fires("a6", "HighErrorRate"))).as("one at a time").isEqualTo("NEEDS_PERSON");
        investigations.finished(run(tries), Web.JSON.valueToTree(result("NEEDS_PERSON", "a5")));
        assertThat(stateOf(tries)).isEqualTo("NEEDS_PERSON");
        assertThat(investigations.resting()).isFalse();
        postAs(ravi(), "/api/v1/incidents/" + alone + "/investigations", Map.of()).andExpect(status().isAccepted());
        assertThat(stateOf(alone)).isEqualTo("INVESTIGATING");
        postAs(ravi(), "/api/v1/incidents/" + alone + "/investigations", Map.of()).andExpect(status().isConflict());
        assertThat(auditCount("incident.investigate")).isEqualTo(1);
    }

    @Test
    void theAgentsDoNotTouchASeverityThatAPersonSet() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        postAs(ravi(), "/api/v1/incidents/" + id + "/severity", Map.of("severity", "SEV4")).andExpect(status().isNoContent());
        investigations.finished(run(id), Web.JSON.valueToTree(result("DONE", "shop")));
        assertThat(incident(id).at("/incident/severity").asString()).isEqualTo("SEV4");
        UUID other = fires("users", "HighErrorRate");
        investigations.finished(run(other), Web.JSON.valueToTree(result("DONE", "users")));
        assertThat(incident(other).at("/incident/severity").asString()).isEqualTo("SEV1");
    }

    @Test
    void theAgentsLookAtAnIncidentOnceAtATime() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        // What is left when a change was asked for and refused while they were on it.
        sql.sql("UPDATE incident SET status = 'NEEDS_PERSON' WHERE id = ?").param(id).update();
        postAs(ravi(), "/api/v1/incidents/" + id + "/investigations", Map.of()).andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("The agents are looking at this incident already"));
        investigations.failed(run(id), "x");
        postAs(ravi(), "/api/v1/incidents/" + id + "/investigations", Map.of()).andExpect(status().isAccepted());
    }

    @Test
    void peopleWorkOnAnIncidentAndCloseIt() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        UUID run = run(id);
        String path = "/api/v1/incidents/" + id;
        postAs(ravi(), path + "/notes", Map.of("text", "Looking at the logs")).andExpect(status().isCreated());
        postAs(ravi(), path + "/notes", Map.of("text", " ")).andExpect(status().isBadRequest());
        postAs(ravi(), path + "/assignment", Map.of()).andExpect(status().isNoContent());
        postAs(as("mia", "RESPONDER"), path + "/assignment", Map.of()).andExpect(status().isNoContent());
        postAs(ravi(), path + "/severity", Map.of("severity", "SEV4")).andExpect(status().isNoContent());
        postAs(as("vera", "VIEWER"), path + "/notes", Map.of("text", "Hello")).andExpect(status().isForbidden());
        Map<String, String> fixed = Map.of("outcome", "FIXED", "rootCause", "BAD_CONFIG", "note", "The pool was too small");
        postAs(ravi(), path + "/closing", fixed).andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("An alert is still firing, so this is not over"));
        ends("shop", "HighErrorRate", clock.instant());
        postAs(ravi(), path + "/closing", Map.of("outcome", "FIXED", "rootCause", "MOON", "note", "The pool was too small"))
                .andExpect(status().isBadRequest());
        postAs(ravi(), path + "/closing", fixed).andExpect(status().isNoContent());
        postAs(ravi(), path + "/closing", fixed).andExpect(status().isConflict());
        var seen = incident(id);
        assertThat(seen.at("/incident/rootCause").asString()).isEqualTo("BAD_CONFIG");
        assertThat(seen.at("/incident/assignee").asString()).isEqualTo("mia");
        assertThat(seen.get("timeline").valueStream().map(line -> line.get("text").asString())).contains("Looking at the logs",
                "Took this incident", "Took this incident over from ravi", "Changed the severity from SEV2 to SEV4",
                "Closed as fixed. The pool was too small");
        investigations.finished(run, Web.JSON.valueToTree(result("DONE", "shop")));
        assertThat(stateOf(id)).as("the agents come too late").isEqualTo("CLOSED");
        UUID next = fires("shop", "HighErrorRate", clock.instant().plusSeconds(1));
        incidents.closeQuiet();
        UUID other = run(next);
        sql.sql("UPDATE incident SET status = 'CLOSED' WHERE id = ?").param(next).update();
        investigations.failed(other, "x");
        assertThat(stateOf(next)).isEqualTo("CLOSED");
    }

    @Test
    void aFalseAlarmStaysSilentUntilItEndsAndStartsAnew() throws Exception {
        Instant since = clock.instant();
        UUID id = fires("shop", "HighErrorRate", since);
        postAs(ravi(), "/api/v1/incidents/" + id + "/closing", Map.of("outcome", "FALSE_ALARM", "note", "The limit is wrong"))
                .andExpect(status().isNoContent());
        assertThat(fires("shop", "HighErrorRate", since)).isEqualTo(id);
        assertThat(stateOf(id)).isEqualTo("CLOSED");
        assertThat(fires("shop", "HighErrorRate", since.plusSeconds(60))).isNotEqualTo(id);
        UUID twice = fires("users", "HighErrorRate", since);
        postAs(ravi(), "/api/v1/incidents/" + twice + "/closing", Map.of("outcome", "DUPLICATE", "note", "The same as the other"))
                .andExpect(status().isNoContent());
    }

    @Test
    void listsShowTheWorstFirstAndNobodySeesAnotherCompany() throws Exception {
        service("big", 1);
        UUID small = fires("small", "HighErrorRate");
        UUID big = fires("big", "HighErrorRate");
        var page = read(ravi(), "/api/v1/incidents");
        assertThat(page.get("total").asInt()).isEqualTo(2);
        assertThat(page.at("/incidents/0/id").asString()).isEqualTo(big.toString());
        assertThat(read(ravi(), "/api/v1/incidents?service=small").at("/incidents/0/id").asString()).isEqualTo(small.toString());
        assertThat(read(ravi(), "/api/v1/incidents?status=CLOSED&page=0").get("pages").asInt()).isZero();
        String mine = company;
        company = "somebody-else";
        assertThat(read(ravi(), "/api/v1/incidents").get("total").asInt()).isZero();
        mvc.perform(get("/api/v1/incidents/" + small).with(ravi())).andExpect(status().isNotFound());
        postAs(ravi(), "/api/v1/incidents/" + small + "/notes", Map.of("text", "Hello")).andExpect(status().isNotFound());
        company = mine;
        mvc.perform(get("/api/v1/incidents")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/incidents?status=ODD").with(ravi())).andExpect(status().isBadRequest());
    }

    @Test
    void anEventThatWasNotSentWaitsLongerEachTimeAndSentOnesAreRemoved(@Autowired Outbox outbox) throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        Outbox.Waiting event = outbox.claim(1000, Duration.ofSeconds(60)).stream()
                .filter(waiting -> waiting.eventKey().equals(id.toString())).findFirst().orElseThrow();
        assertThat(outbox.claim(1000, Duration.ofSeconds(60))).as("it belongs to one replica").isEmpty();
        for (int[] tryAndWait : new int[][] {{0, 1}, {3, 8}, {20, 60}}) {
            outbox.failed(new Outbox.Waiting(event.id(), "t", "k", "{}", tryAndWait[0]), "no broker");
            long wait = sql.sql("SELECT extract(epoch FROM next_attempt_at - now())::bigint FROM outbox_event WHERE id = ?")
                    .param(event.id()).query(Long.class).single();
            assertThat(wait).isBetween(tryAndWait[1] - 2L, tryAndWait[1] + 1L);
        }
        clock.ahead(Duration.ofDays(1));
        while (relay.relay() > 0) {
            // until everything is sent
        }
        assertThat(relay.cleanUp()).isZero();
        clock.ahead(Duration.ofDays(9));
        assertThat(relay.cleanUp()).isPositive();
    }

    @Test
    void anAnswerWhileAChangeIsOnItsWayMovesNothing() throws Exception {
        UUID id = fires("shop", "HighErrorRate");
        UUID run = run(id);
        sql.sql("UPDATE incident SET status = 'CHANGING' WHERE id = ?").param(id).update();
        investigations.finished(run, Web.JSON.valueToTree(result("DONE", "shop")));
        assertThat(stateOf(id)).isEqualTo("CHANGING");
        assertThat(incident(id).at("/incident/rootCause").asString()).isEqualTo("BAD_DEPLOY");
    }
}
