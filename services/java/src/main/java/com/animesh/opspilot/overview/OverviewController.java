// Author: Animesh Kumar Dubey
package com.animesh.opspilot.overview;

import com.animesh.opspilot.investigations.Investigations;
import com.animesh.opspilot.outbox.Outbox;
import com.animesh.opspilot.policy.Freeze;
import com.animesh.opspilot.security.Caller;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerRegistry;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** The numbers on the first page of the console. */
@RestController
public class OverviewController {
    private final JdbcClient sql;
    private final Investigations investigations;
    private final Freeze freeze;
    private final CircuitBreakerRegistry breakers;
    private final Clock clock;

    public OverviewController(JdbcClient sql, Investigations investigations, Freeze freeze,
            CircuitBreakerRegistry breakers, Clock clock) {
        this.sql = sql;
        this.investigations = investigations;
        this.freeze = freeze;
        this.breakers = breakers;
        this.clock = clock;
    }

    public record Hour(Instant hour, long alerts, long incidents) {
    }

    /** @param medianMinutes from the first alert to the end, over the last 30 days; null without an incident */
    public record Overview(Instant at, long open, long serious, long needPerson, long waitForApproval, long changes,
            long verified, long undone, Double medianMinutes, boolean agentsAnswer, boolean sandboxAnswers,
            Freeze.State freeze, List<Hour> hours) {
    }

    private record Incidents(long open, long serious, long needPerson, Double medianMinutes) {
    }

    private record Counted(long waiting, long finished, long verified, long undone) {
    }

    @GetMapping("/api/v1/overview")
    Overview overview(Caller caller) {
        Instant now = clock.instant();
        Incidents incidents = sql.sql("SELECT count(*) FILTER (WHERE status <> 'CLOSED') AS open, "
                + "count(*) FILTER (WHERE status <> 'CLOSED' AND severity IN ('SEV1', 'SEV2')) AS serious, "
                + "count(*) FILTER (WHERE status IN ('NEEDS_PERSON', 'READY')) AS need_person, "
                + "percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM closed_at - opened_at) / 60) "
                + "FILTER (WHERE closed_at > :month AND outcome IN ('FIXED', 'RECOVERED')) AS median_minutes "
                + "FROM incident WHERE tenant = :tenant").param("tenant", caller.tenant())
                .param("month", Outbox.utc(now.minus(30, ChronoUnit.DAYS))).query(Incidents.class).single();
        Counted changes = sql.sql("SELECT count(*) FILTER (WHERE status = 'WAITING_APPROVAL') AS waiting, "
                + "count(*) FILTER (WHERE finished_at > :week AND command_status <> 'NONE') AS finished, "
                + "count(*) FILTER (WHERE finished_at > :week AND status = 'VERIFIED') AS verified, "
                + "count(*) FILTER (WHERE finished_at > :week AND status = 'UNDONE') AS undone "
                + "FROM change WHERE tenant = :tenant").param("tenant", caller.tenant())
                .param("week", Outbox.utc(now.minus(7, ChronoUnit.DAYS))).query(Counted.class).single();
        return new Overview(now, incidents.open(), incidents.serious(), incidents.needPerson(), changes.waiting(),
                changes.finished(), changes.verified(), changes.undone(), incidents.medianMinutes(),
                !investigations.resting(), answers("sandbox-simulate") && answers("sandbox-command"),
                freeze.of(caller.tenant()), hours(caller.tenant(), now));
    }

    private boolean answers(String breaker) {
        return breakers.circuitBreaker(breaker).getState() != CircuitBreaker.State.OPEN;
    }

    private List<Hour> hours(String tenant, Instant now) {
        return sql.sql("""
                SELECT hour, (SELECT count(*) FROM alert a WHERE a.tenant = :tenant AND a.received_at >= hour
                        AND a.received_at < hour + interval '1 hour') AS alerts,
                    (SELECT count(*) FROM incident i WHERE i.tenant = :tenant AND i.opened_at >= hour
                        AND i.opened_at < hour + interval '1 hour') AS incidents
                FROM generate_series(date_trunc('hour', :now::timestamptz) - interval '23 hours',
                    date_trunc('hour', :now::timestamptz), interval '1 hour') AS hour ORDER BY hour""")
                .param("now", Outbox.utc(now)).param("tenant", tenant).query(Hour.class).list();
    }
}
