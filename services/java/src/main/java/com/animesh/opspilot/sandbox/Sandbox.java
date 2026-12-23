// Author: Animesh Kumar Dubey
package com.animesh.opspilot.sandbox;

import com.animesh.opspilot.changes.Boundary.Permit;
import com.animesh.opspilot.changes.Change;
import com.animesh.opspilot.config.Guards;
import com.animesh.opspilot.config.Guards.Guard;
import com.animesh.opspilot.config.OpsPilotProperties;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.spec.PKCS8EncodedKeySpec;
import java.time.Clock;
import java.time.Instant;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.BiConsumer;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Talks to the sandbox, which is the only place where changes run. Every request is signed with an
 * Ed25519 key. The sandbox has the public half only, so nobody who breaks into it can write a command.
 */
@Component
public class Sandbox {
    private final RestClient trying;
    private final RestClient running;
    private final Guard simulate;
    private final Guard command;
    private final Guard undo;
    private final PrivateKey key;
    private final ObjectMapper json;
    private final OpsPilotProperties settings;
    private final Clock clock;

    public Sandbox(@Qualifier("simulateRestClient") RestClient trying, @Qualifier("commandRestClient") RestClient running,
            Guards guards, OpsPilotProperties settings, ObjectMapper json, Clock clock) {
        this.trying = trying;
        this.running = running;
        this.simulate = guards.named("sandbox-simulate", settings.sandbox().simulate());
        this.command = guards.named("sandbox-command", settings.sandbox().command());
        // Looking and taking back have a breaker of their own: they must still be tried when commands fail.
        this.undo = guards.named("sandbox-undo", settings.sandbox().command());
        this.key = key(settings.sandbox().signingKey());
        this.json = json;
        this.settings = settings;
        this.clock = clock;
    }

    private static PrivateKey key(String encoded) {
        try {
            return KeyFactory.getInstance("Ed25519")
                    .generatePrivate(new PKCS8EncodedKeySpec(Base64.getDecoder().decode(encoded)));
        } catch (GeneralSecurityException error) {
            throw new IllegalStateException("COMMAND_PRIVATE_KEY has to be an Ed25519 key in PKCS#8 form", error);
        }
    }

    private record Wanted(Change.Action action, String service, JsonNode parameters) {
    }

    private record Command(UUID commandId, UUID changeId, Change.Action action, String service, JsonNode parameters,
            List<String> approvedBy, Instant expiresAt) {
    }

    /** @param status DONE, REFUSED, UNDONE or VOID */
    public record Result(String status, String detail, JsonNode before, JsonNode after) {
    }

    /** Tries a change on a copy of the sandbox. Nothing is changed. */
    public JsonNode simulate(Change change) {
        return simulate.call(() -> post(trying, "/v1/simulations",
                new Wanted(change.action(), change.service(), json.readTree(change.parameters())), JsonNode.class));
    }

    /** Sends the command, once. Whoever calls this treats a lost answer as unknown and never sends again. */
    public Result run(Permit permit) {
        Change change = permit.change();
        return command.call(() -> post(running, "/v1/commands", new Command(change.id(), change.id(), change.action(),
                change.service(), json.readTree(change.parameters()), permit.people(),
                clock.instant().plus(settings.changes().commandWithin())), Result.class));
    }

    /** Puts everything back as it was. A command that never arrived is refused from then on. */
    public Result undo(UUID commandId) {
        return undo.call(() -> post(running, "/v1/commands/" + commandId + "/undo", Map.of(), Result.class));
    }

    /** How the service is now, each signal against its limit. */
    public JsonNode health(String service) {
        String path = "/v1/services/" + service;
        return undo.call(() -> present(trying.get().uri(path).headers(all -> sign(all::set, "GET", path, "")).retrieve()
                .body(JsonNode.class)));
    }

    private <T> T post(RestClient http, String path, Object content, Class<T> answer) {
        String body = json.writeValueAsString(content);
        return present(http.post().uri(path).contentType(MediaType.APPLICATION_JSON)
                .headers(all -> sign(all::set, "POST", path, body)).body(body).retrieve().body(answer));
    }

    private static <T> T present(T answer) {
        if (answer == null) {
            throw new RestClientException("The sandbox gave an empty answer");
        }
        return answer;
    }

    /** The signature covers the method, the path and the time, so a request cannot be used for something else. */
    private void sign(BiConsumer<String, String> header, String method, String path, String body) {
        String at = Long.toString(clock.instant().getEpochSecond());
        try {
            Signature signature = Signature.getInstance("Ed25519");
            signature.initSign(key);
            signature.update((at + "." + method + "." + path + "." + body).getBytes(StandardCharsets.UTF_8));
            header.accept("X-Signed-At", at);
            header.accept("X-Signature", Base64.getEncoder().encodeToString(signature.sign()));
        } catch (GeneralSecurityException error) {
            throw new IllegalStateException(error);
        }
    }
}
