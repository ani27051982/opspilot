// Author: Animesh Kumar Dubey
package com.animesh.opspilot.knowledge;

import com.animesh.opspilot.security.Caller;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

/** How reliable the services were, from the history in the lakehouse. */
@RestController
@RequestMapping("/api/v1/reports/reliability")
public class ReportController {
    static final List<String> COLUMNS = List.of("service", "incidents", "sev1", "alerts", "medianMinutes", "longestMinutes");
    private final AgentService agents;

    public ReportController(AgentService agents) {
        this.agents = agents;
    }

    @GetMapping
    JsonNode report(Caller caller, @RequestParam LocalDate from, @RequestParam LocalDate to) {
        return agents.report("/v1/reports/reliability", caller.tenant(), Map.of("from", from, "to", to));
    }

    @GetMapping(path = "/file", produces = "text/csv")
    ResponseEntity<String> file(Caller caller, @RequestParam LocalDate from, @RequestParam LocalDate to) {
        String rows = report(caller, from, to).path("services").valueStream()
                .map(row -> COLUMNS.stream().map(column -> cell(row.path(column).asString("")))
                        .collect(Collectors.joining(",")) + "\r\n").collect(Collectors.joining());
        return ResponseEntity.ok().header(HttpHeaders.CONTENT_DISPOSITION,
                "attachment; filename=reliability-" + from + "-" + to + ".csv")
                .body(String.join(",", COLUMNS) + "\r\n" + rows);
    }

    /** Quoted, and never the start of a formula when a spreadsheet opens the file. */
    static String cell(String value) {
        String safe = value.matches("(?s)[=+@\t\r].*|-(?![0-9]+(\\.[0-9]+)?$).*") ? "'" + value : value;
        return safe.matches("[A-Za-z0-9 .:_-]*") ? safe : '"' + safe.replace("\"", "\"\"") + '"';
    }
}
