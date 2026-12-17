package com.airline.flights;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

record FlightInstance(UUID id, String sourceBatch, String sourceRecordId, String flightNumber,
                      String departureAirport, String arrivalAirport, LocalDate operatingDate,
                      OffsetDateTime scheduledDeparture, Status status, long version,
                      String sourceSystem, String externalFlightId, OffsetDateTime recoveryDeparture) {
    enum Status {
        SCHEDULED, ON_TIME, DELAYED, CANCELLED, DEPARTED, LANDED
    }

    record StatusChange(long version, Status previousStatus, Status status, String actor, String reason,
                        OffsetDateTime changedAt) {}

    record SourceRecord(String sourceBatch, String sourceRecordId) {}

    record ImportRequest(@NotBlank @Size(max = 128) String sourceBatch,
                         @Pattern(regexp = "[A-Za-z0-9][A-Za-z0-9._-]{0,79}") String sourceSystem,
                         @NotNull @Size(min = 1, max = 1000) List<@NotNull @Valid ImportFlight> flights) {}

    record ImportFlight(@NotBlank @Size(max = 128) String sourceRecordId,
                        @NotBlank @Size(max = 128) String flightNumber,
                        @NotNull @Pattern(regexp = "[A-Z][A-Z0-9]{3}") String departureAirport,
                        @NotNull @Pattern(regexp = "[A-Z][A-Z0-9]{3}") String arrivalAirport,
                        @NotNull OffsetDateTime scheduledDeparture,
                        @Size(min = 1, max = 128) String externalFlightId) {}

    record ImportResult(int created, int reused) {}

    record FlightPage(List<FlightInstance> items, int page, int size, boolean hasNext) {}

    record StatusRequest(@NotNull @Min(0) Long expectedVersion, @NotNull Status status,
                         @NotBlank @Size(max = 500) String reason) {}
}
