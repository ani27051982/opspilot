// Author: Animesh Kumar Dubey
package com.animesh.opspilot.policy;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.config.Problem;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.security.Caller;
import com.animesh.opspilot.security.SecurityConfiguration;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.Clock;
import java.time.Instant;
import java.util.Map;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** The switch that stops every change of a company. A change that is already running is still checked and undone. */
@RestController
@RequestMapping("/api/v1/freeze")
public class Freeze {
    private final JdbcClient sql;
    private final AuditTrail audit;
    private final Clock clock;

    public Freeze(JdbcClient sql, AuditTrail audit, Clock clock) {
        this.sql = sql;
        this.audit = audit;
        this.clock = clock;
    }

    public record State(boolean frozen, String reason, String changedBy, Instant changedAt) {
    }

    public record Wish(@NotNull Boolean frozen, @NotBlank @Size(min = 5, max = 500) String reason) {
    }

    @GetMapping
    public State state(Caller caller) {
        return of(caller.tenant());
    }

    public State of(String tenant) {
        return sql.sql("SELECT frozen, reason, changed_by, changed_at FROM change_freeze WHERE tenant = ?").param(tenant)
                .query(State.class).optional().orElse(new State(false, null, null, null));
    }

    /** Everybody on call may stop changes; only an administrator allows them again. */
    @PutMapping
    @Transactional
    public State set(Caller caller, @Valid @RequestBody Wish wish) {
        if (!wish.frozen() && !caller.has(SecurityConfiguration.PLATFORM_ADMIN)) {
            throw Problem.forbidden("Only a platform administrator can allow changes again");
        }
        sql.sql("INSERT INTO change_freeze (tenant, frozen, reason, changed_by, changed_at) VALUES (?, ?, ?, ?, ?) "
                + "ON CONFLICT (tenant) DO UPDATE SET frozen = excluded.frozen, reason = excluded.reason, "
                + "changed_by = excluded.changed_by, changed_at = excluded.changed_at")
                .params(caller.tenant(), wish.frozen(), wish.reason(), caller.name(), Outbox.utc(clock.instant())).update();
        audit.add(caller.tenant(), caller.name(), wish.frozen() ? "changes.frozen" : "changes.allowed", "freeze",
                Map.of("reason", wish.reason()));
        return of(caller.tenant());
    }
}
