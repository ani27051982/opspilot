// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import java.util.List;
import java.util.Map;

/** Stands in for the agent service. */
final class AgentStub {
    final Web web = new Web(asked -> switch (asked.path()) {
        case "/v1/reports/reliability" -> Map.of("services", List.of(
                Map.of("service", "shop", "incidents", 3, "sev1", 1, "alerts", 9, "medianMinutes", 20.5, "longestMinutes", 30),
                Map.of("service", "=1+1", "incidents", "a,\"b\"", "sev1", "-x", "alerts", "-1+1", "medianMinutes", -1.5)), "query", asked.query());
        case "/v1/impact" -> asked.query().contains("service=void") ? null : Map.of("impact", List.of());
        case "/v1/runbooks/RB-LOCKED" -> throw new Web.Refused(409, "{\"detail\":\"This one is locked\"}");
        case "/v1/runbooks/RB-ODD" -> throw new Web.Refused(400, "");
        default -> Map.of("path", asked.path(), "query", String.valueOf(asked.query()), "body", asked.body());
    });
}
