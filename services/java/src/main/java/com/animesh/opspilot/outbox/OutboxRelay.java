// Author: Animesh Kumar Dubey
package com.animesh.opspilot.outbox;

import com.animesh.opspilot.config.OpsPilotProperties;
import com.animesh.opspilot.outbox.Outbox.Waiting;
import java.time.Clock;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.support.SendResult;
import org.springframework.stereotype.Component;

/**
 * Sends what the outbox holds. A batch is claimed in one short transaction and sent outside any
 * transaction, so a slow broker never holds the database. Every event is sent at least once.
 */
@Component
public class OutboxRelay {
    private static final Logger LOG = LoggerFactory.getLogger(OutboxRelay.class);
    private static final long ANSWER_SECONDS = 40; // above the producer's delivery timeout of 30 s
    private final Outbox outbox;
    private final KafkaTemplate<String, String> kafka;
    private final OpsPilotProperties.Outbox settings;
    private final Clock clock;

    public OutboxRelay(Outbox outbox, KafkaTemplate<String, String> kafka, OpsPilotProperties properties, Clock clock) {
        this.outbox = outbox;
        this.kafka = kafka;
        this.settings = properties.outbox();
        this.clock = clock;
    }

    /** Sends one batch and returns how many events Kafka took. */
    public int relay() {
        List<Waiting> batch = outbox.claim(settings.batch(), settings.claimFor());
        List<CompletableFuture<SendResult<String, String>>> answers = batch.stream().map(this::send).toList();
        List<UUID> sent = new ArrayList<>();
        for (int i = 0; i < batch.size(); i++) {
            Waiting event = batch.get(i);
            try {
                answers.get(i).get(ANSWER_SECONDS, TimeUnit.SECONDS);
                sent.add(event.id());
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
                break; // the claims run out and the events are sent again
            } catch (Exception error) {
                LOG.warn("Event {} was not sent, try {}: {}", event.id(), event.attempts() + 1, error.getMessage());
                outbox.failed(event, String.valueOf(error.getMessage()));
            }
        }
        outbox.sent(sent);
        return sent.size();
    }

    private CompletableFuture<SendResult<String, String>> send(Waiting event) {
        try {
            return kafka.send(event.topic(), event.eventKey(), event.payload());
        } catch (RuntimeException error) {
            return CompletableFuture.failedFuture(error); // for example no broker to ask for the topic
        }
    }

    public int cleanUp() {
        return outbox.removeSentBefore(clock.instant().minus(settings.keepSentFor()));
    }
}
