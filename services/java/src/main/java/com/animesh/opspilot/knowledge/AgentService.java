// Author: Animesh Kumar Dubey
package com.animesh.opspilot.knowledge;

import com.animesh.opspilot.config.Guards;
import com.animesh.opspilot.config.Guards.Guard;
import com.animesh.opspilot.config.OpsPilotProperties;
import java.net.URI;
import java.util.Map;
import java.util.function.Function;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.util.UriBuilder;
import tools.jackson.databind.JsonNode;

/**
 * Reads what the agent service knows: signals, logs, the map of services, runbooks and reports.
 * Reports take longer than the rest, so they have limits of their own and cannot hold up a page.
 */
@Component
public class AgentService {
    private final RestClient reading;
    private final RestClient reporting;
    private final Guard read;
    private final Guard report;

    public AgentService(@Qualifier("readRestClient") RestClient reading, @Qualifier("reportRestClient") RestClient reporting,
            Guards guards, OpsPilotProperties settings) {
        this.reading = reading;
        this.reporting = reporting;
        this.read = guards.named("agent-read", settings.agents().read());
        this.report = guards.named("agent-report", settings.agents().report());
    }

    JsonNode get(String path, String tenant, Map<String, ?> query) {
        return read.call(() -> present(reading.get().uri(address(path, tenant, query)).retrieve().body(JsonNode.class)));
    }

    JsonNode report(String path, String tenant, Map<String, ?> query) {
        return report.call(() -> present(reporting.get().uri(address(path, tenant, query)).retrieve().body(JsonNode.class)));
    }

    JsonNode put(String path, String tenant, Object body) {
        return read.call(() -> present(reading.put().uri(address(path, tenant, Map.of()))
                .contentType(MediaType.APPLICATION_JSON).body(body).retrieve().body(JsonNode.class)));
    }

    /** Values go in as template variables, so nothing in them can change the address. */
    private static Function<UriBuilder, URI> address(String path, String tenant, Map<String, ?> query) {
        return builder -> {
            builder.path(path).queryParam("tenant", "{tenant}");
            query.keySet().forEach(name -> builder.queryParam(name, "{" + name + "}"));
            Map<String, Object> values = new java.util.HashMap<>(query);
            values.put("tenant", tenant);
            return builder.build(values);
        };
    }

    private static JsonNode present(JsonNode answer) {
        if (answer == null) {
            throw new RestClientException("The agent service gave an empty answer");
        }
        return answer;
    }
}
