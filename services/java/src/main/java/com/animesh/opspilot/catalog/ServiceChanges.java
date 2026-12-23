// Author: Animesh Kumar Dubey
package com.animesh.opspilot.catalog;

import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** Deployments and changed settings. Most incidents begin with one, so the agents look at them first. */
@Service
public class ServiceChanges {
    private final JdbcClient sql;
    private final Outbox outbox;

    public ServiceChanges(JdbcClient sql, Outbox outbox) {
        this.sql = sql;
        this.outbox = outbox;
    }

    public enum Kind { DEPLOY, CONFIG }

    public record Report(@NotNull @Pattern(regexp = ServiceEntry.NAME) String service, @NotNull Kind kind,
            @NotBlank @Size(max = 300) String summary, @NotBlank @Size(max = 80) String by,
            @Size(max = 80) String version, @Size(max = 80) String previousVersion, @NotNull Instant at) {
    }

    /** Returns false for a repeat. */
    @Transactional
    public boolean add(Caller source, String key, Report report) {
        boolean fresh = sql.sql("INSERT INTO service_change (id, tenant, source, event_key, service, kind, summary, made_by, "
                + "version, previous_version, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING")
                .params(UUID.randomUUID(), source.tenant(), source.name(), key, report.service(), report.kind().name(),
                        report.summary(), report.by(), report.version(), report.previousVersion(),
                        Outbox.utc(report.at())).update() == 1;
        if (fresh) {
            outbox.add(Outbox.CHANGES, source.tenant() + ":" + report.service(), "service.changed", source.tenant(), report);
        }
        return fresh;
    }

    public record Seen(String service, Kind kind, String summary, String by, String version, String previousVersion,
            Instant at) {
    }

    public List<Seen> latest(String tenant, String service) {
        return sql.sql("SELECT service, kind, summary, made_by AS \"by\", version, previous_version, at FROM service_change "
                + "WHERE tenant = :tenant AND (:service::text IS NULL OR service = :service) ORDER BY at DESC LIMIT 20")
                .param("tenant", tenant).param("service", service).query(Seen.class).list();
    }
}
