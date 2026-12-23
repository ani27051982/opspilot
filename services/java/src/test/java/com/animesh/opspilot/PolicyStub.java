// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import java.util.List;
import java.util.Map;
import tools.jackson.databind.JsonNode;

/** Stands in for Open Policy Agent. The real rules have tests of their own, next to them. */
final class PolicyStub {
    volatile int approvals = 1;
    volatile String denies;
    volatile String empty;
    final Web web = new Web(asked -> {
        if (!asked.path().equals("/v1/data/opspilot/change")) {
            throw new Web.Refused(404, "{}");
        }
        return answer(Web.JSON.readTree(asked.body()).get("input"));
    });

    private Object answer(JsonNode input) {
        if (empty != null) {
            return empty.equals("nothing") ? null : Web.JSON.readTree(empty);
        }
        String no = input.get("frozen").asBoolean() ? "Changes are frozen" : denies;
        return Map.of("result", Map.of("allow", no == null, "reasons", no == null ? List.of() : List.of(no),
                "approvals", approvals));
    }

    JsonNode lastQuestion() {
        return Web.JSON.readTree(web.asked.getLast().body()).get("input");
    }

    void reset() {
        approvals = 1;
        denies = null;
        empty = null;
        web.broken = 0;
    }
}
