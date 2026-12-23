// Author: Animesh Kumar Dubey
package com.animesh.opspilot.config;

import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/** Every setting of this service. The values are in application.yml, with a reason where one is needed. */
@ConfigurationProperties("opspilot")
public record OpsPilotProperties(@DefaultValue Map<String, Source> sources, Alerts alerts, Agents agents, Policy policy,
        Sandbox sandbox, Changes changes, Outbox outbox, Audit audit) {

    /** A system that sends signed events. It belongs to one company. */
    public record Source(String tenant, String secret) {
    }

    /**
     * @param groupWithin an alert of a connected service joins an incident that is not older than this
     * @param closeWhenQuietFor an incident without alerts closes by itself after this time
     * @param overAfter a source repeats what still fires; after so long without a word the alert counts as over
     */
    public record Alerts(Duration signedWithin, Duration groupWithin, Duration closeWhenQuietFor, Duration overAfter) {
    }

    /**
     * @param lookAfter so long the agents wait after the first alert, so that its neighbours are there too
     * @param deadline after this time without an answer, a person takes over
     * @param restAfter so many failures in a row, and new incidents go to a person at once
     */
    public record Agents(boolean enabled, Duration lookAfter, Duration deadline, int restAfter, Duration restFor, URI baseUrl,
            String clientRegistration, Call read, Call report) {
    }

    /** How one kind of outside call is protected. */
    public record Call(Duration timeout, int atOnce, int window, int minimumCalls, Duration openFor) {
    }

    public record Policy(URI baseUrl, Call call) {
    }

    /** @param signingKey the private Ed25519 key, base64 of its PKCS#8 form */
    public record Sandbox(URI baseUrl, String signingKey, Call simulate, Call command) {
    }

    /**
     * @param lookAgain how often a waiting change looks for approvals itself, should a wake-up be lost
     * @param settle time for a change to show an effect before its health is judged
     * @param healthyInARow so many good answers in a row are enough
     */
    public record Changes(Duration approveWithin, Duration lookAgain, List<Duration> retries, Duration commandWithin,
            Duration settle, Duration checkEvery, int checks, int healthyInARow, Duration staleAfter) {
    }

    /** @param claimFor longer than any single send can take, or two replicas could send one event */
    public record Outbox(int batch, Duration claimFor, Duration keepSentFor) {
    }

    /** @param endpoint object storage other than Amazon S3; empty uses S3 itself */
    public record Audit(boolean archiveEnabled, Storage storage, String bucket, String endpoint, String region,
            boolean pathStyle, Duration keepFor) {
        public enum Storage { S3, GCS, AZURE }
    }
}
