// Author: Animesh Kumar Dubey
package com.animesh.opspilot.investigations;

import com.animesh.opspilot.config.Problem;
import java.util.UUID;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** Hears what the agents say. It is advice: nothing here can start a change. */
@Component
public class InvestigationListener {
    static final String TOPIC = "opspilot.investigations";
    private final Investigations investigations;
    private final ObjectMapper json;

    public InvestigationListener(Investigations investigations, ObjectMapper json) {
        this.investigations = investigations;
        this.json = json;
    }

    enum Kind { step, result, failed }

    record Message(UUID runId, Kind kind, JsonNode step, JsonNode result, String reason) {
    }

    @KafkaListener(topics = TOPIC)
    void told(String body) {
        Message message = json.readValue(body, Message.class);
        if (message.runId() == null || message.kind() == null) {
            throw Problem.unusable("The message names no investigation");
        }
        try {
            switch (message.kind()) {
                case step -> investigations.step(message.runId(), message.step());
                case result -> investigations.finished(message.runId(), message.result());
                default -> investigations.failed(message.runId(), String.valueOf(message.reason()));
            }
        } catch (NullPointerException | IllegalArgumentException | java.time.DateTimeException wrong) {
            throw Problem.unusable("The message is not complete: " + wrong.getMessage());
        }
    }
}
