package com.airline.platform.analytics;

import jakarta.validation.Valid;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.UUID;

@RestController
class RecoveryApplicationEventController {
    private final RecoveryApplicationEvents events;
    private final byte[] authorization;

    RecoveryApplicationEventController(RecoveryApplicationEvents events,
                                       @Value("${AIRLINE_RECOVERY_EVENTS_TOKEN:}") String token) {
        this.events = events;
        this.authorization = token.isBlank() ? null : ("Bearer " + token).getBytes(StandardCharsets.UTF_8);
    }

    @PostMapping(value = "/internal/recovery/application-events", consumes = MediaType.APPLICATION_JSON_VALUE)
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void receive(@RequestHeader(value = HttpHeaders.AUTHORIZATION, defaultValue = "") String received,
                 @Valid @RequestBody RecoveryApplicationEvents.Event event) {
        if (authorization == null) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        }
        if (!MessageDigest.isEqual(authorization, received.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        events.receive(event);
    }

    @GetMapping("/api/recovery/flight-adjustments/{flightId}")
    RecoveryApplicationEvents.Projection latest(@PathVariable UUID flightId) {
        return events.latest(flightId);
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<ProblemDetail> requestError(ResponseStatusException failure) {
        return ResponseEntity.status(failure.getStatusCode()).body(failure.getBody());
    }
}
