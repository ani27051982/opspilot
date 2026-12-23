// Author: Animesh Kumar Dubey
package com.animesh.opspilot.audit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.animesh.opspilot.config.OpsPilotProperties.Audit;
import com.animesh.opspilot.config.OpsPilotProperties.Audit.Storage;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.web.client.HttpClientErrorException;

/** Google Cloud Storage and Azure Blob Storage: a small server that refuses to change a file. */
class AuditStorageTest {
    private final Map<String, String> files = new ConcurrentHashMap<>();
    private final List<String> seen = new ArrayList<>();
    private HttpServer server;
    private String address;

    @BeforeEach
    void start() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        address = "127.0.0.1:" + server.getAddress().getPort();
        server.createContext("/", this::answer);
        server.start();
    }

    @AfterEach
    void stop() {
        server.stop(0);
    }

    private synchronized void answer(HttpExchange exchange) throws IOException {
        String path = exchange.getRequestURI().getPath();
        String body = new String(exchange.getRequestBody().readAllBytes());
        var headers = exchange.getRequestHeaders();
        String answer = "";
        int status = 200;
        if (path.endsWith("/token")) {
            seen.add(path + " " + headers.getFirst("Metadata-Flavor") + " " + body);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            answer = "{\"access_token\": \"of-the-pod\"}";
        } else if (!"Bearer of-the-pod".equals(headers.getFirst("Authorization"))) {
            status = 401;
        } else if (exchange.getRequestMethod().equals("PUT")) {
            status = files.putIfAbsent(path, body) == null ? 201 : 403;
            seen.add("PUT " + headers.getFirst("x-ms-blob-type") + " " + headers.getFirst("Content-Type"));
        } else {
            answer = files.getOrDefault(path, "");
            status = files.containsKey(path) ? 200 : 404;
        }
        exchange.sendResponseHeaders(status, answer.isEmpty() ? -1 : answer.length());
        exchange.getResponseBody().write(answer.getBytes());
        exchange.close();
    }

    private AuditStorage storage(Storage kind, Map<String, String> env) {
        return AuditStorage.of(new Audit(true, kind, "audit", "http://" + address, "", false, Duration.ofDays(1)), env);
    }

    @Test
    void googleCloudTakesAFileOnce() {
        try (AuditStorage storage = storage(Storage.GCS, Map.of("GCE_METADATA_HOST", address))) {
            storage.put("audit/aurora/1-2.ndjson", "{}\n", Instant.now());
            storage.put("audit/aurora/1-2.ndjson", "{}\n", Instant.now()); // after a restart in between
            assertThatThrownBy(() -> storage.put("audit/aurora/1-2.ndjson", "changed", Instant.now()))
                    .isInstanceOf(HttpClientErrorException.Forbidden.class);
        }
        assertThat(files).containsExactly(Map.entry("/audit/audit/aurora/1-2.ndjson", "{}\n"));
        assertThat(seen.getFirst()).isEqualTo("/computeMetadata/v1/instance/service-accounts/default/token Google ");
        assertThat(seen).filteredOn("PUT null application/x-ndjson"::equals).hasSize(2); // the second and last was refused
    }

    @Test
    void azureTakesTheTokenThatKubernetesGave(@TempDir Path folder) throws IOException {
        Path token = Files.writeString(folder.resolve("token"), "from-kubernetes");
        Map<String, String> env = Map.of("AZURE_AUTHORITY_HOST", "http://" + address + "/", "AZURE_TENANT_ID", "our-tenant",
                "AZURE_CLIENT_ID", "our-client", "AZURE_FEDERATED_TOKEN_FILE", token.toString());
        AuditStorage storage = storage(Storage.AZURE, env);
        storage.put("a.ndjson", "{}\n", Instant.now());
        assertThat(files).containsKey("/audit/a.ndjson");
        assertThat(seen.getFirst()).startsWith("/our-tenant/oauth2/v2.0/token").contains("client_assertion=from-kubernetes",
                "client_id=our-client", "scope=https%3A%2F%2Fstorage.azure.com%2F.default");
        assertThat(seen.getLast()).isEqualTo("PUT BlockBlob application/x-ndjson");
        Files.delete(token);
        assertThatThrownBy(() -> storage.put("b.ndjson", "", Instant.now())).isInstanceOf(UncheckedIOException.class);
    }
}
