// Author: Animesh Kumar Dubey
package com.animesh.opspilot.audit;

import com.animesh.opspilot.config.OpsPilotProperties;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.S3ClientBuilder;
import software.amazon.awssdk.services.s3.model.ObjectLockMode;
import tools.jackson.databind.JsonNode;

/** Object storage that keeps a file unchanged until its time is over. */
interface AuditStorage extends AutoCloseable {
    void put(String key, String body, Instant keepUntil);

    @Override
    default void close() {
    }

    static AuditStorage of(OpsPilotProperties.Audit settings, Map<String, String> env) {
        return switch (settings.storage()) {
            case S3 -> new S3(settings);
            case GCS -> new Web(settings, Map.of(), () -> googleToken(env));
            case AZURE -> new Web(settings, Map.of("x-ms-blob-type", "BlockBlob", "x-ms-version", "2021-12-02"),
                    () -> azureToken(env));
        };
    }

    /** Amazon S3 and everything that speaks its protocol. Every file gets its own lock. */
    final class S3 implements AuditStorage {
        private final S3Client client;
        private final String bucket;

        S3(OpsPilotProperties.Audit settings) {
            S3ClientBuilder builder = S3Client.builder().region(Region.of(settings.region()))
                    .httpClientBuilder(UrlConnectionHttpClient.builder()).forcePathStyle(settings.pathStyle());
            if (!settings.endpoint().isBlank()) {
                builder.endpointOverride(URI.create(settings.endpoint()));
            }
            this.client = builder.build();
            this.bucket = settings.bucket();
        }

        @Override
        public void put(String key, String body, Instant keepUntil) {
            client.putObject(put -> put.bucket(bucket).key(key).contentType("application/x-ndjson")
                    .objectLockMode(ObjectLockMode.COMPLIANCE).objectLockRetainUntilDate(keepUntil), RequestBody.fromString(body));
        }

        @Override
        public void close() {
            client.close();
        }
    }

    /**
     * Google Cloud Storage and Azure Blob Storage, with the pod's own identity. The bucket (or container)
     * locks each new file by its own policy, which Terraform sets, so the time is not sent here.
     */
    final class Web implements AuditStorage {
        private final RestClient http = client();
        private final String folder;
        private final Map<String, String> headers;
        private final Supplier<String> token;

        Web(OpsPilotProperties.Audit settings, Map<String, String> headers, Supplier<String> token) {
            this.folder = settings.endpoint() + "/" + settings.bucket() + "/";
            this.headers = headers;
            this.token = token;
        }

        @Override
        public void put(String key, String body, Instant keepUntil) {
            String bearer = token.get();
            // A locked file cannot be written again, so look whether a try before a restart did it.
            if (body.equals(read(key, bearer))) {
                return;
            }
            http.put().uri(URI.create(folder + key)).headers(all -> {
                headers.forEach(all::set);
                all.setBearerAuth(bearer);
            }).contentType(MediaType.APPLICATION_NDJSON).body(body).retrieve().toBodilessEntity();
        }

        private String read(String key, String bearer) {
            try {
                return http.get().uri(URI.create(folder + key)).headers(all -> {
                    headers.forEach(all::set);
                    all.setBearerAuth(bearer);
                }).retrieve().body(String.class);
            } catch (HttpClientErrorException.NotFound e) {
                return null;
            }
        }
    }

    private static RestClient client() {
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory();
        factory.setReadTimeout(Duration.ofSeconds(30));
        return RestClient.builder().requestFactory(factory).build();
    }

    /** From the metadata server of Google Cloud, which knows the account of the pod. */
    private static String googleToken(Map<String, String> env) {
        String server = env.getOrDefault("GCE_METADATA_HOST", "metadata.google.internal");
        return client().get().uri("http://" + server + "/computeMetadata/v1/instance/service-accounts/default/token")
                .header("Metadata-Flavor", "Google").retrieve().body(JsonNode.class).get("access_token").asString();
    }

    /** Azure gives a token for the one that Kubernetes put into a file of the pod (workload identity). */
    private static String azureToken(Map<String, String> env) {
        MultiValueMap<String, String> form = new LinkedMultiValueMap<>();
        form.set("grant_type", "client_credentials");
        form.set("client_id", env.get("AZURE_CLIENT_ID"));
        form.set("scope", "https://storage.azure.com/.default");
        form.set("client_assertion_type", "urn:ietf:params:oauth:client-assertion-type:jwt-bearer");
        try {
            form.set("client_assertion", Files.readString(Path.of(env.get("AZURE_FEDERATED_TOKEN_FILE"))));
        } catch (java.io.IOException e) {
            throw new java.io.UncheckedIOException(e);
        }
        return client().post().uri(env.get("AZURE_AUTHORITY_HOST") + env.get("AZURE_TENANT_ID") + "/oauth2/v2.0/token")
                .contentType(MediaType.APPLICATION_FORM_URLENCODED).body(form).retrieve().body(JsonNode.class)
                .get("access_token").asString();
    }
}
