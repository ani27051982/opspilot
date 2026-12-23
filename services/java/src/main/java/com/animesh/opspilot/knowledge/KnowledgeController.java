// Author: Animesh Kumar Dubey
package com.animesh.opspilot.knowledge;

import com.animesh.opspilot.audit.AuditTrail;
import com.animesh.opspilot.catalog.Catalog;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

/** The evidence explorer, the map of services and the runbooks. */
@RestController
@RequestMapping("/api/v1")
public class KnowledgeController {
    private final AgentService agents;
    private final Catalog catalog;
    private final AuditTrail audit;
    private final TransactionTemplate transaction;

    public KnowledgeController(AgentService agents, Catalog catalog, AuditTrail audit, TransactionTemplate transaction) {
        this.agents = agents;
        this.catalog = catalog;
        this.audit = audit;
        this.transaction = transaction;
    }

    public record Section(@NotNull @Size(min = 3, max = 200) String title, @NotNull @Size(min = 10, max = 4000) String text) {
    }

    public record Runbook(@NotNull @Size(min = 3, max = 200) String title,
            @NotEmpty @Size(max = 20) List<@NotNull @Valid Section> sections) {
    }

    @GetMapping("/services/{name}/evidence")
    JsonNode evidence(Caller caller, @PathVariable String name,
            @RequestParam(defaultValue = "60") @Min(5) @Max(1440) int minutes) {
        catalog.get(caller.tenant(), name);
        return agents.get("/v1/evidence", caller.tenant(), Map.of("service", name, "minutes", minutes));
    }

    @GetMapping("/services/{name}/impact")
    JsonNode impact(Caller caller, @PathVariable String name) {
        catalog.get(caller.tenant(), name);
        return agents.get("/v1/impact", caller.tenant(), Map.of("service", name));
    }

    @GetMapping("/service-map")
    JsonNode map(Caller caller) {
        return agents.get("/v1/map", caller.tenant(), Map.of());
    }

    @GetMapping("/logs")
    JsonNode logs(Caller caller, @RequestParam @Size(min = 2, max = 200) String text,
            @RequestParam(required = false) String service,
            @RequestParam(defaultValue = "60") @Min(5) @Max(1440) int minutes) {
        Map<String, Object> query = new HashMap<>(Map.of("text", text, "minutes", minutes));
        if (service != null) {
            query.put("service", service);
        }
        return agents.get("/v1/logs", caller.tenant(), query);
    }

    @GetMapping("/runbooks")
    JsonNode runbooks(Caller caller, @RequestParam @Size(min = 2, max = 500) String text) {
        return agents.get("/v1/runbooks", caller.tenant(), Map.of("text", text));
    }

    /** Runbooks steer the agents, so every new version is on record before it counts. */
    @PutMapping("/runbooks/{id}")
    JsonNode save(Caller caller, @PathVariable @Pattern(regexp = "[A-Za-z0-9-]{2,40}") String id,
            @Valid @RequestBody Runbook runbook) {
        transaction.executeWithoutResult(tx -> audit.add(caller.tenant(), caller.name(), "runbook.saved", id,
                Map.of("title", runbook.title(), "sections", runbook.sections().size())));
        return agents.put("/v1/runbooks/" + id, caller.tenant(), runbook);
    }

    @GetMapping("/models")
    JsonNode models(Caller caller) {
        return agents.get("/v1/models", caller.tenant(), Map.of());
    }
}
