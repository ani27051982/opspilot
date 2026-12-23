// Author: Animesh Kumar Dubey
package com.animesh.opspilot.alerts;

import com.animesh.opspilot.alerts.Alerts.Taken;
import com.animesh.opspilot.catalog.CatalogController;
import com.animesh.opspilot.security.Caller;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Pattern;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class AlertController {
    private final Alerts alerts;

    public AlertController(Alerts alerts) {
        this.alerts = alerts;
    }

    @PostMapping("/api/v1/alerts")
    @ResponseStatus(HttpStatus.ACCEPTED)
    Taken take(Caller source, @RequestHeader("Idempotency-Key") @Pattern(regexp = CatalogController.KEY) String key,
            @Valid @RequestBody Alert.Report report) {
        return alerts.take(source, key, report);
    }
}
