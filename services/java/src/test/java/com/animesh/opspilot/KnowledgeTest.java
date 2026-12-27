// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.request.RequestPostProcessor;

/** The catalog of services, and what the agent service knows about them. */
class KnowledgeTest extends Platform {
    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "knowledge");
    }

    private RequestPostProcessor olga() {
        return as("olga", "VIEWER", "PLATFORM_ADMIN");
    }

    private long told(String type) {
        return sql.sql("SELECT count(*) FROM outbox_event WHERE event_type = ? AND payload LIKE ?")
                .params(type, "%\"" + company + "\"%").query(Long.class).single();
    }

    @Test
    void aServiceIsRegisteredByItsPipelineAndCorrectedByAPerson() throws Exception {
        service("shop", 2, "db");
        service("shop", 2, "db"); // at every start
        assertThat(told("service.saved")).isEqualTo(1);
        service("shop", 3, "db");
        service("shop", 2, "db");
        signed("/api/v1/service-events", key("service"), Map.of("name", "shop", "team", "Other", "tier", 2, "dependsOn", List.of("db")))
                .andExpect(jsonPath("$.changed").value(true));
        service("shop", 2, "db");
        service("shop", 2, "db", "cache");
        assertThat(told("service.saved")).isEqualTo(6);
        putAs(olga(), "/api/v1/services/shop", Map.of("team", "Checkout", "tier", 1, "dependsOn", List.of("db")))
                .andExpect(status().isOk()).andExpect(jsonPath("$.revision").value(7)).andExpect(jsonPath("$.tier").value(1));
        service("shop", 2, "db", "cache"); // a person knows better
        assertThat(told("service.saved")).isEqualTo(7);
        signed("/api/v1/service-events", key("service"), Map.of("name", "shop", "team", "T", "tier", 4, "language", "Rust",
                "dependsOn", List.of())).andExpect(jsonPath("$.changed").value(true));
        var shop = read(olga(), "/api/v1/services").get(0);
        assertThat(shop.get("language").asString()).isEqualTo("Rust");
        assertThat(shop.get("team").asString()).isEqualTo("Checkout");
        assertThat(shop.get("edited").asBoolean()).isTrue();
        assertThat(auditCount("service.edited")).isEqualTo(1);
        putAs(olga(), "/api/v1/services/moon", Map.of("team", "Checkout", "tier", 1, "dependsOn", List.of()))
                .andExpect(status().isNotFound());
        putAs(ravi(), "/api/v1/services/shop", Map.of("team", "Checkout", "tier", 1, "dependsOn", List.of()))
                .andExpect(status().isForbidden());
        signed("/api/v1/service-events", key("service"), Map.of("name", "../x", "team", "T", "tier", 4, "dependsOn", List.of()))
                .andExpect(status().isBadRequest());
    }

    @Test
    void deploymentsAreKeptOnce() throws Exception {
        Map<String, Object> deploy = Map.of("service", "shop", "kind", "DEPLOY", "summary", "New prices", "by", "pipeline",
                "version", "v2", "previousVersion", "v1", "at", Instant.now().toString());
        String key = key("change");
        signed("/api/v1/change-events", key, deploy).andExpect(jsonPath("$.repeated").value(false));
        signed("/api/v1/change-events", key, deploy).andExpect(jsonPath("$.repeated").value(true));
        assertThat(told("service.changed")).isEqualTo(1);
        assertThat(read(ravi(), "/api/v1/service-changes?service=shop").get(0).get("by").asString()).isEqualTo("pipeline");
        assertThat(read(ravi(), "/api/v1/service-changes?service=db")).isEmpty();
        assertThat(read(ravi(), "/api/v1/service-changes")).hasSize(1);
    }

    @Test
    void theConsoleReadsWhatTheAgentServiceKnows() throws Exception {
        service("shop", 1);
        assertThat(read(ravi(), "/api/v1/services/shop/evidence?minutes=30").get("query").asString())
                .contains("tenant=" + company, "service=shop", "minutes=30");
        mvc.perform(get("/api/v1/services/moon/evidence").with(ravi())).andExpect(status().isNotFound());
        mvc.perform(get("/api/v1/services/shop/evidence?minutes=1").with(ravi())).andExpect(status().isBadRequest());
        assertThat(read(ravi(), "/api/v1/service-map").get("path").asString()).isEqualTo("/v1/map");
        assertThat(json(mvc.perform(get("/api/v1/logs").param("text", "a&tenant=x").param("service", "shop").with(ravi())))
                .get("query").asString())
                .as("a search cannot ask for another company").contains("tenant=" + company, "text=a&tenant=x");
        assertThat(read(ravi(), "/api/v1/logs?text=oops").get("query").asString()).doesNotContain("service");
        assertThat(read(ravi(), "/api/v1/runbooks?text=slow").get("query").asString()).contains("text=slow");
        assertThat(read(ravi(), "/api/v1/models").get("path").asString()).isEqualTo("/v1/models");
        mvc.perform(get("/api/v1/services/moon/impact").with(ravi())).andExpect(status().isNotFound());
        assertThat(read(ravi(), "/api/v1/services/shop/impact").get("impact")).isEmpty();
        service("void", 4);
        mvc.perform(get("/api/v1/services/void/impact").with(ravi())).andExpect(status().isServiceUnavailable())
                .andExpect(header().string("Retry-After", "10"));
        AGENTS.web.broken = 401; // our own sign-in is wrong, not the person's
        mvc.perform(get("/api/v1/models").with(ravi())).andExpect(status().isBadGateway());
        AGENTS.web.broken = 403;
        mvc.perform(get("/api/v1/models").with(ravi())).andExpect(status().isBadGateway());
    }

    @Test
    void aBreakerThatOpensIsInTheLogAndOnTheFirstPage(@Autowired CircuitBreakerRegistry breakers) throws Exception {
        for (String name : List.of("sandbox-simulate", "sandbox-command")) {
            breakers.circuitBreaker(name).transitionToOpenState();
            assertThat(read(ravi(), "/api/v1/overview").get("sandboxAnswers").asBoolean()).isFalse();
            breakers.circuitBreaker(name).reset();
        }
        assertThat(read(ravi(), "/api/v1/overview").get("sandboxAnswers").asBoolean()).isTrue();
        assertThat(read(ravi(), "/api/v1/overview").get("medianMinutes").isNull()).isTrue();
    }

    @Test
    void aRunbookIsOnRecordBeforeItCounts() throws Exception {
        Map<String, Object> book = Map.of("title", "Slow shop", "sections", List.of(Map.of("title", "First", "text", "Look at the pool of connections")));
        putAs(olga(), "/api/v1/runbooks/RB-90", book).andExpect(status().isOk()).andExpect(jsonPath("$.path").value("/v1/runbooks/RB-90"));
        putAs(ravi(), "/api/v1/runbooks/RB-90", book).andExpect(status().isForbidden());
        putAs(olga(), "/api/v1/runbooks/RB_90", book).andExpect(status().isBadRequest());
        putAs(olga(), "/api/v1/runbooks/RB-LOCKED", book).andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("This one is locked"));
        putAs(olga(), "/api/v1/runbooks/RB-ODD", book).andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.detail").value("The agent service refused this request"));
        assertThat(auditCount("runbook.saved")).isEqualTo(3);
    }

    @Test
    void theReportIsAFileToo() throws Exception {
        assertThat(read(ravi(), "/api/v1/reports/reliability?from=2026-12-01&to=2026-12-31").get("query").asString())
                .contains("from=2026-12-01", "to=2026-12-31", "tenant=" + company);
        String file = mvc.perform(get("/api/v1/reports/reliability/file?from=2026-12-01&to=2026-12-31").with(ravi()))
                .andExpect(header().string("Content-Disposition", "attachment; filename=reliability-2026-12-01-2026-12-31.csv"))
                .andReturn().getResponse().getContentAsString();
        assertThat(file.split("\r\n")).containsExactly("service,incidents,sev1,alerts,medianMinutes,longestMinutes",
                "shop,3,1,9,20.5,30", "\"'=1+1\",\"a,\"\"b\"\"\",\"'-x\",\"'-1+1\",-1.5,");
        mvc.perform(get("/api/v1/reports/reliability?from=x&to=y").with(ravi())).andExpect(status().isBadRequest());
    }
}
