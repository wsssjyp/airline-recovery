package com.airline.platform.analytics;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.server.ResponseStatusException;

import java.net.http.HttpClient;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.net.URI;
import java.util.List;
import java.util.UUID;

@Component
class RecoveryFlightClient {
    private final RestClient http;
    private final String sourceSystem;
    private final ClientCredentials credentials;

    RecoveryFlightClient(RestClient.Builder builder,
                         @Value("${AIRLINE_FLIGHT_SERVICE_URL:}") String baseUrl,
                         @Value("${AIRLINE_FLIGHT_SERVICE_USER:operator}") String username,
                         @Value("${AIRLINE_FLIGHT_SERVICE_PASSWORD:}") String password,
                         @Value("${AIRLINE_FLIGHT_SOURCE_SYSTEM:}") String sourceSystem,
                         @Value("${AIRLINE_OIDC_ISSUER:}") String issuer,
                         @Value("${AIRLINE_OIDC_TOKEN_ENDPOINT:}") String tokenEndpoint,
                         @Value("${AIRLINE_OIDC_RECOVERY_CLIENT_ID:airline-recovery}") String clientId,
                         @Value("${AIRLINE_OIDC_RECOVERY_SECRET:}") String clientSecret) {
        this.sourceSystem = sourceSystem.isBlank() ? null : sourceSystem;
        if (baseUrl.isBlank()) {
            this.http = null;
            this.credentials = null;
            return;
        }
        var factory = new JdkClientHttpRequestFactory(HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(3)).build());
        factory.setReadTimeout(Duration.ofSeconds(15));
        var flightBuilder = builder.clone().requestFactory(factory)
                .baseUrl(baseUrl.replaceFirst("/+$", "") + "/api/v1/flight-instances")
                .defaultHeader("X-Requested-With", "XMLHttpRequest");
        if (issuer.isBlank()) {
            flightBuilder.defaultHeaders(headers -> headers.setBasicAuth(username, password));
            this.credentials = null;
        } else {
            if (tokenEndpoint.isBlank() || clientSecret.isBlank()) {
                throw new IllegalArgumentException("OIDC flight integration requires a token endpoint and a recovery client secret");
            }
            this.credentials = new ClientCredentials(builder.clone().requestFactory(factory)
                    .defaultHeaders(headers -> headers.setBasicAuth(clientId, clientSecret)).build(), URI.create(tokenEndpoint));
        }
        this.http = flightBuilder.build();
    }

    record Lookup(String sourceBatch, String sourceSystem, List<String> recordIds) {}
    record Flight(UUID id, Long version, String flightNumber, String departureAirport, String arrivalAirport,
                  OffsetDateTime scheduledDeparture) {}
    record Match(String recordId, Flight flight) {}
    record Change(UUID flightId, long expectedVersion, OffsetDateTime recoveryDeparture) {}
    record Command(UUID caseId, UUID artifactVersion, List<Change> changes) {}
    record Receipt(UUID caseId, UUID artifactVersion, int appliedFlights, OffsetDateTime appliedAt) {}

    boolean enabled() {
        return http != null;
    }

    List<Match> lookup(String batch, List<String> ids) {
        return post("/source-lookup", new Lookup(batch, sourceSystem, ids), new ParameterizedTypeReference<>() {});
    }

    Receipt apply(Command command) {
        Receipt receipt = post("/recovery-applications", command, new ParameterizedTypeReference<>() {});
        if (!command.caseId().equals(receipt.caseId()) || !command.artifactVersion().equals(receipt.artifactVersion())
                || command.changes().size() != receipt.appliedFlights() || receipt.appliedAt() == null) {
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "航班服务返回了无法核对的应用回执");
        }
        return receipt;
    }

    private <T> T post(String path, Object payload, ParameterizedTypeReference<T> type) {
        if (!enabled()) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "当前环境未配置航班服务");
        }
        try {
            var request = http.post().uri(path).contentType(MediaType.APPLICATION_JSON);
            if (credentials != null) {
                request.headers(headers -> headers.setBearerAuth(credentials.token()));
            }
            T response = request.body(payload).retrieve().body(type);
            if (response == null) {
                throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "航班服务返回了空响应");
            }
            return response;
        } catch (RestClientResponseException failure) {
            if (failure.getStatusCode().value() == 409 || failure.getStatusCode().value() == 404) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "航班已变更或已应用其他方案，请重新核对案例", failure);
            }
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "航班服务拒绝了请求，请检查服务配置", failure);
        } catch (RestClientException failure) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "航班服务暂不可用，可重试原请求", failure);
        }
    }

    private static final class ClientCredentials {
        private final RestClient http;
        private final URI endpoint;
        private String accessToken;
        private Instant refreshAt = Instant.EPOCH;

        ClientCredentials(RestClient http, URI endpoint) {
            this.http = http;
            this.endpoint = endpoint;
        }

        record Token(String access_token, long expires_in) {}

        synchronized String token() {
            if (Instant.now().isBefore(refreshAt)) {
                return accessToken;
            }
            var form = new LinkedMultiValueMap<String, String>();
            form.add("grant_type", "client_credentials");
            Token token = http.post().uri(endpoint).contentType(MediaType.APPLICATION_FORM_URLENCODED)
                    .body(form).retrieve().body(Token.class);
            if (token == null || token.access_token() == null || token.access_token().isBlank() || token.expires_in() <= 0) {
                throw new RestClientException("Invalid recovery service token response");
            }
            accessToken = token.access_token();
            refreshAt = Instant.now().plusSeconds(Math.max(0, token.expires_in() - 30));
            return accessToken;
        }
    }
}
