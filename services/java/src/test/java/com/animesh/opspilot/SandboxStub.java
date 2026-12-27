// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

/** Stands in for the sandbox. It checks every signature and does what a test tells it. */
final class SandboxStub {
    private static final KeyPair KEYS = keys();
    volatile boolean helps = true;
    volatile boolean warns = true;
    volatile String refusesToTry;
    volatile int losesSimulations;
    volatile boolean healthy = true;
    volatile String command = "DONE"; // DONE, REFUSED, or lost, 422, 500
    volatile int failsUndos;
    volatile int losesHealth;
    volatile boolean neverCame;
    final Map<String, AtomicInteger> commands = new ConcurrentHashMap<>();
    final Map<String, AtomicInteger> undos = new ConcurrentHashMap<>();
    final Web web = new Web(this::answer);

    private static KeyPair keys() {
        try {
            return KeyPairGenerator.getInstance("Ed25519").generateKeyPair();
        } catch (GeneralSecurityException error) {
            throw new IllegalStateException(error);
        }
    }

    static String privateKey() {
        return Base64.getEncoder().encodeToString(KEYS.getPrivate().getEncoded());
    }

    private Object answer(Web.Asked asked) throws Exception {
        Signature check = Signature.getInstance("Ed25519");
        check.initVerify(KEYS.getPublic());
        check.update((asked.at() + "." + asked.method() + "." + asked.path() + "." + asked.body())
                .getBytes(StandardCharsets.UTF_8));
        if (!check.verify(Base64.getDecoder().decode(asked.signature()))) {
            throw new Web.Refused(401, "{}");
        }
        if (asked.path().equals("/v1/simulations")) {
            if (losesSimulations-- > 0) {
                throw new Web.Refused(503, "");
            }
            if (refusesToTry != null) {
                throw new Web.Refused(422, refusesToTry);
            }
            return Map.of("helps", helps, "warnings", helps || !warns ? List.of() : List.of("db would get worse"), "signals", List.of());
        }
        if (asked.path().equals("/v1/commands")) {
            String id = Web.JSON.readTree(asked.body()).get("commandId").asString();
            commands.computeIfAbsent(id, key -> new AtomicInteger()).incrementAndGet();
            return switch (command) {
                case "lost" -> null;
                case "422" -> throw new Web.Refused(422, "{\"detail\":\"not on the list\"}");
                case "500" -> throw new Web.Refused(500, "");
                default -> Map.of("commandId", id, "status", command, "detail", "It says " + command,
                        "before", Map.of("version", "v2"), "after", Map.of("version", "v1"));
            };
        }
        if (asked.path().endsWith("/undo")) {
            undos.computeIfAbsent(asked.path().split("/")[3], key -> new AtomicInteger()).incrementAndGet();
            if (failsUndos-- > 0) {
                throw new Web.Refused(503, "");
            }
            if (neverCame) {
                return Web.JSON.readTree("{\"status\":\"VOID\",\"detail\":\"The command never came\",\"before\":null,\"after\":null}");
            }
            return Map.of("status", "UNDONE", "detail", "Put back as it was", "after", Map.of("version", "v2"));
        }
        if (losesHealth-- > 0) {
            throw new Web.Refused(503, "");
        }
        return Map.of("healthy", healthy, "signals", List.of());
    }

    int commandsOf(Object change) {
        return commands.getOrDefault(change.toString(), new AtomicInteger()).get();
    }

    int undosOf(Object change) {
        return undos.getOrDefault(change.toString(), new AtomicInteger()).get();
    }

    void reset() {
        helps = true;
        warns = true;
        refusesToTry = null;
        losesSimulations = 0;
        healthy = true;
        command = "DONE";
        failsUndos = 0;
        losesHealth = 0;
        neverCame = false;
        web.broken = 0;
    }
}
