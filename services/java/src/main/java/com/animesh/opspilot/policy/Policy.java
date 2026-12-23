// Author: Animesh Kumar Dubey
package com.animesh.opspilot.policy;

import com.animesh.opspilot.config.Guards;
import com.animesh.opspilot.config.Guards.Guard;
import com.animesh.opspilot.config.OpsPilotProperties;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Asks Open Policy Agent whether a change is allowed. The rules are in policy/change.rego, so they can
 * be read, tested and changed without this service. No answer means no.
 */
@Component
public class Policy {
    private final RestClient http;
    private final Guard guard;

    public Policy(@Qualifier("policyRestClient") RestClient http, Guards guards, OpsPilotProperties settings) {
        this.http = http;
        this.guard = guards.named("policy", settings.policy().call());
    }

    /** What the rules look at. */
    public record Question(String tenant, String service, int tier, String action, Map<String, Object> parameters,
            String risk, String severity, boolean frozen, long changesInTheLastHour) {
    }

    /** @param approvals how many people other than the requester have to agree */
    public record Answer(boolean allow, List<String> reasons, int approvals) {
    }

    private record Result(Answer result) {
    }

    /** @throws RestClientException or NotCalledException when the policy does not answer */
    public Answer ask(Question question) {
        return guard.call(() -> {
            Result said = http.post().uri("/v1/data/opspilot/change").contentType(MediaType.APPLICATION_JSON)
                    .body(Map.of("input", question)).retrieve().body(Result.class);
            // Without the policy file the answer is empty. That must never count as a yes.
            if (said == null || said.result() == null || said.result().reasons() == null) {
                throw new RestClientException("The policy gave no decision");
            }
            return said.result();
        });
    }
}
