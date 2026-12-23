// Author: Animesh Kumar Dubey
package com.animesh.opspilot;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;

/** A small HTTP server that writes down what it was asked. */
final class Web {
    static final ObjectMapper JSON = JsonMapper.builder().build();
    final HttpServer server;
    final List<Asked> asked = new CopyOnWriteArrayList<>();
    volatile int broken; // an HTTP status that every call gets, or 0

    record Asked(String method, String path, String query, String body, String at, String signature, String token) {
    }

    interface Handler {
        /** @return null for an empty answer */
        Object answer(Asked asked) throws Exception;
    }

    static final class Refused extends Exception {
        final int status;
        final String body;

        Refused(int status, String body) {
            this.status = status;
            this.body = body;
        }
    }

    Web(Handler handler) {
        try {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.createContext("/", exchange -> {
            var headers = exchange.getRequestHeaders();
            Asked one = new Asked(exchange.getRequestMethod(), exchange.getRequestURI().getPath(),
                    exchange.getRequestURI().getQuery(), new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8),
                    headers.getFirst("X-Signed-At"), headers.getFirst("X-Signature"), headers.getFirst("Authorization"));
            asked.add(one);
            if (broken != 0) {
                answer(exchange, broken, "{}");
                return;
            }
            try {
                Object body = handler.answer(one);
                answer(exchange, 200, body == null ? "" : JSON.writeValueAsString(body));
            } catch (Refused refused) {
                answer(exchange, refused.status, refused.body);
            } catch (Exception error) {
                answer(exchange, 500, String.valueOf(error));
            }
        });
        server.start();
    }

    private static void answer(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, bytes.length == 0 ? -1 : bytes.length);
        try (exchange) {
            exchange.getResponseBody().write(bytes);
        }
    }

    static String hmac(String secret, String text) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return HexFormat.of().formatHex(mac.doFinal(text.getBytes(StandardCharsets.UTF_8)));
    }

    String url() {
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }
}
