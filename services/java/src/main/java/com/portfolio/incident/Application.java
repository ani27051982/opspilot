// Author: Animesh Kumar Dubey
package com.portfolio.incident;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import java.util.Map;

@SpringBootApplication
public class Application {
    public static void main(String[] args) { SpringApplication.run(Application.class, args); }
}

@RestController
class HealthController {
    @GetMapping("/api/v1/health")
    Map<String, String> health() { return Map.of("status", "ok", "service", "incident-api"); }

    @GetMapping("/api/v1/private")
    Map<String, String> privateResource() { return Map.of("access", "authenticated"); }
}
