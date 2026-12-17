package com.airline.flights;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import java.net.http.HttpClient;
import java.time.Duration;

@Component
class FlightRecoveryEventDispatcher {
    private static final Logger log = LoggerFactory.getLogger(FlightRecoveryEventDispatcher.class);
    private final FlightRecoveryOutbox outbox;
    private final RestClient http;

    FlightRecoveryEventDispatcher(FlightRecoveryOutbox outbox, RestClient.Builder builder,
                                  @Value("${FLIGHT_RECOVERY_EVENTS_URL:}") String baseUrl,
                                  @Value("${AIRLINE_RECOVERY_EVENTS_TOKEN:}") String token) {
        this.outbox = outbox;
        if (baseUrl.isBlank()) {
            this.http = null;
            return;
        }
        if (token.isBlank()) {
            throw new IllegalArgumentException("AIRLINE_RECOVERY_EVENTS_TOKEN is required when the event publisher is enabled");
        }
        var factory = new JdkClientHttpRequestFactory(HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(3)).build());
        factory.setReadTimeout(Duration.ofSeconds(10));
        this.http = builder.requestFactory(factory).baseUrl(baseUrl.replaceFirst("/+$", ""))
                .defaultHeaders(headers -> headers.setBearerAuth(token)).build();
    }

    @Scheduled(fixedDelay = 1000)
    void dispatch() {
        if (http != null) {
            outbox.claim().ifPresent(this::send);
        }
    }

    private void send(FlightRecoveryOutbox.Delivery delivery) {
        var event = outbox.event(delivery.caseId());
        try {
            var result = http.post().uri("/internal/recovery/application-events").contentType(MediaType.APPLICATION_JSON)
                    .body(event).retrieve().toBodilessEntity();
            if (!result.getStatusCode().is2xxSuccessful()) {
                reschedule(delivery, "http_" + result.getStatusCode().value());
                return;
            }
        } catch (RestClientResponseException error) {
            reschedule(delivery, "http_" + error.getStatusCode().value());
            return;
        } catch (RestClientException error) {
            reschedule(delivery, "transport");
            return;
        }
        outbox.delivered(delivery);
    }

    private void reschedule(FlightRecoveryOutbox.Delivery delivery, String error) {
        outbox.retry(delivery, error);
        log.warn("Recovery application event {} attempt {} deferred ({})", delivery.caseId(), delivery.attempt(), error);
    }
}
