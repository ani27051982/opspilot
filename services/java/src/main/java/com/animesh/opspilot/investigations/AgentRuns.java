// Author: Animesh Kumar Dubey
package com.animesh.opspilot.investigations;

import com.animesh.opspilot.security.Caller;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** The page that shows how the agents are doing. */
@RestController
public class AgentRuns {
    private final JdbcClient sql;

    public AgentRuns(JdbcClient sql) {
        this.sql = sql;
    }

    /** @param modelCalls null when the agents gave no answer */
    public record Run(UUID runId, UUID incidentId, String number, String title, String status, String requestedBy,
            Instant startedAt, Instant finishedAt, String reason, String rootCauseTitle, Double confidence,
            Integer modelCalls) {
    }

    @GetMapping("/api/v1/agent-runs")
    List<Run> latest(Caller caller) {
        return sql.sql("SELECT r.run_id, r.incident_id, 'INC-' || i.number AS number, i.title, r.status, r.requested_by, "
                + "r.started_at, r.finished_at, r.reason, r.result ->> 'rootCauseTitle' AS root_cause_title, "
                + "(r.result ->> 'confidence')::float AS confidence, (r.result ->> 'modelCalls')::int AS model_calls "
                + "FROM investigation r JOIN incident i ON i.id = r.incident_id WHERE r.tenant = ? "
                + "ORDER BY r.started_at DESC LIMIT 50").param(caller.tenant()).query(Run.class).list();
    }
}
