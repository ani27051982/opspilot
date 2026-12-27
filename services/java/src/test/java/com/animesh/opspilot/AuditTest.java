// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.asyncDispatch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.animesh.opspilot.audit.AuditArchive;
import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.config.OpsPilotProperties.Audit;
import com.animesh.opspilot.config.OpsPilotProperties.Audit.Storage;
import com.animesh.opspilot.overview.Gauges;
import com.sun.net.httpserver.HttpServer;
import io.micrometer.core.instrument.MeterRegistry;
import java.net.InetSocketAddress;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataAccessException;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.transaction.IllegalTransactionStateException;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

class AuditTest extends Platform {
    @Autowired
    private AuditTrail trail;
    @Autowired
    private TransactionTemplate transaction;
    @Autowired
    private ObjectMapper json;
    @Autowired
    private Gauges gauges;
    @Autowired
    private MeterRegistry meters;

    @DynamicPropertySource
    static void own(DynamicPropertyRegistry registry) {
        database(registry, "audit");
    }

    private void write(int entries) {
        transaction.executeWithoutResult(tx -> {
            for (int i = 0; i < entries; i++) {
                trail.add(company, "anna", "test.done", "PAY-" + i, Map.of("b", i, "a", "ä"));
            }
        });
    }

    @Test
    void theTrailCanBeReadCheckedAndExported() throws Exception {
        write(1100);
        JsonNode newest = read(as("otto", "AUDITOR"), "/api/v1/audit");
        assertThat(newest).hasSize(50);
        assertThat(newest.get(0).get("seq").asInt()).isEqualTo(1100);
        assertThat(read(as("otto", "AUDITOR"), "/api/v1/audit?before=3")).hasSize(2);
        assertThat(read(as("otto", "AUDITOR"), "/api/v1/audit?subject=PAY-7")).hasSize(1);
        mvc.perform(get("/api/v1/audit/check").with(as("otto", "AUDITOR"))).andExpect(jsonPath("$.intact").value(true))
                .andExpect(jsonPath("$.entries").value(1100));
        var started = mvc.perform(get("/api/v1/audit/export").with(as("otto", "AUDITOR"))).andReturn();
        assertThat(started.getRequest().getAsyncContext().getTimeout()).as("a cut file looks like a whole one")
                .isEqualTo(Duration.ofHours(1).toMillis());
        String file = mvc.perform(asyncDispatch(started)).andExpect(status().isOk())
                .andExpect(header().string("Content-Type", "application/x-ndjson")).andReturn().getResponse()
                .getContentAsString();
        assertThat(file.lines()).hasSize(1100);
        mvc.perform(get("/api/v1/audit").with(as("ravi", "RESPONDER"))).andExpect(status().isForbidden());
    }

    @Test
    void entriesCannotBeChangedAndAChangeWouldShow() {
        write(5);
        assertThatThrownBy(() -> sql.sql("UPDATE audit_entry SET actor = 'x'").update()).isInstanceOf(DataAccessException.class);
        assertThatThrownBy(() -> sql.sql("DELETE FROM audit_entry").update()).isInstanceOf(DataAccessException.class);
        assertThatThrownBy(() -> trail.add(company, "a", "b", "c", Map.of())).isInstanceOf(IllegalTransactionStateException.class);
        gauges.refresh();
        assertThat(meters.get("opspilot.audit.broken").gauge().value()).isZero();
        sql.sql("ALTER TABLE audit_entry DISABLE TRIGGER audit_is_append_only").update();
        sql.sql("UPDATE audit_entry SET actor = 'somebody else' WHERE tenant = ? AND seq = 3").param(company).update();
        assertThat(trail.check(company)).isEqualTo(new AuditTrail.Check(false, 2, 3L));
        sql.sql("DELETE FROM audit_entry WHERE tenant = ? AND seq = 2").param(company).update();
        assertThat(trail.check(company).brokenAt()).isEqualTo(2);
        sql.sql("UPDATE audit_entry SET previous_hash = repeat('1', 64) WHERE tenant = ? AND seq = 1").param(company).update();
        assertThat(trail.check(company).brokenAt()).isEqualTo(1);
        sql.sql("ALTER TABLE audit_entry ENABLE TRIGGER audit_is_append_only").update();
        gauges.refresh();
        assertThat(meters.get("opspilot.audit.broken").gauge().value()).isZero(); // checked once an hour
        clock.ahead(Duration.ofHours(2));
        gauges.refresh();
        assertThat(meters.get("opspilot.audit.broken").gauge().value()).isEqualTo(1);
    }

    @Test
    void theArchiveWritesEachEntryOnceWithALock() throws Exception {
        List<String> puts = new CopyOnWriteArrayList<>();
        HttpServer storage = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        storage.createContext("/", exchange -> {
            puts.add(exchange.getRequestMethod() + " " + exchange.getRequestURI().getPath() + " "
                    + exchange.getRequestHeaders().getFirst("x-amz-object-lock-mode"));
            exchange.getRequestBody().readAllBytes();
            exchange.sendResponseHeaders(200, -1);
            exchange.close();
        });
        storage.start();
        System.setProperty("aws.accessKeyId", "test");
        System.setProperty("aws.secretAccessKey", "test");
        write(3);
        OpsPilotProperties settings = new OpsPilotProperties(null, null, null, null, null, null, null, new Audit(true, Storage.S3, "audit-files",
                "http://127.0.0.1:" + storage.getAddress().getPort(), "eu-central-1", true, Duration.ofDays(10)));
        try (AuditArchive archive = new AuditArchive(trail, sql, json, settings, clock)) {
            clock.ahead(Duration.ofMinutes(5));
            assertThat(archive.oldestWaiting()).isGreaterThanOrEqualTo(300);
            assertThat(archive.archive()).isGreaterThanOrEqualTo(3);
            assertThat(archive.oldestWaiting()).isZero();
            assertThat(archive.archive()).isZero();
            write(1);
            assertThat(archive.archive()).isEqualTo(1);
            assertThat(archive.files(company)).extracting(AuditArchive.Archived::toSeq).containsExactly(4L, 3L);
        } finally {
            storage.stop(0);
            clock.ahead(Duration.ZERO);
        }
        assertThat(puts).contains("PUT /audit-files/audit/" + company + "/000000000001-000000000003.ndjson COMPLIANCE",
                "PUT /audit-files/audit/" + company + "/000000000004-000000000004.ndjson COMPLIANCE");
        assertThat(read(as("otto", "AUDITOR"), "/api/v1/audit/archive")).hasSize(2);
        new AuditArchive(trail, sql, json, new OpsPilotProperties(null, null, null, null, null, null, null,
                new Audit(true, Storage.S3, "b", "", "eu-central-1", false, Duration.ofDays(1))), clock).close(); // Amazon S3 itself
    }

    @Test
    void theArchiveIsOffWithoutASetting(@Autowired AuditArchive archive) {
        assertThat(archive.archive()).isZero();
        archive.close();
    }
}
