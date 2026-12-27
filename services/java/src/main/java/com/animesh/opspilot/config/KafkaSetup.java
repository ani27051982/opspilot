// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.apache.kafka.common.TopicPartition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.ExponentialBackOff;
import tools.jackson.core.JacksonException;

/** What happens to a message that cannot be handled. */
@Configuration
public class KafkaSetup {
    private static final Logger LOG = LoggerFactory.getLogger(KafkaSetup.class);
    public static final String DEAD_LETTER = "opspilot.dead-letter";

    /** Tries again for as long as it takes, unless the message itself is wrong. */
    @Bean
    DefaultErrorHandler errorHandler(KafkaTemplate<String, String> kafka, MeterRegistry meters) {
        Counter unusable = Counter.builder("opspilot.dead.letters").description("Messages that can never be used").register(meters);
        ExponentialBackOff wait = new ExponentialBackOff(500, 2);
        wait.setMaxInterval(30_000);
        DefaultErrorHandler handler = new DefaultErrorHandler(new DeadLetterPublishingRecoverer(kafka, (message, error) -> {
            unusable.increment();
            LOG.warn("A message on {} cannot be used: {}", message.topic(), error.getMessage());
            return new TopicPartition(DEAD_LETTER, -1);
        }), wait);
        // The last one is for words that PostgreSQL cannot store, such as a zero byte from a log line.
        handler.addNotRetryableExceptions(Problem.class, JacksonException.class, DataIntegrityViolationException.class);
        return handler;
    }
}
