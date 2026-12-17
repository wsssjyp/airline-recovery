package com.airline.platform.domain.flight.dto;

import com.airline.platform.domain.flight.entity.FlightStatus;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record FlightCreateRequest(
        @NotBlank @Size(max = 128) String flightNumber,
        @NotBlank @Size(max = 5) String aircraftType,
        @NotBlank @Size(max = 3) String flightType,
        @NotBlank @Size(max = 4) String scheduledDepartureCode4,
        @NotBlank @Size(max = 3) String scheduledDepartureCode3,
        @NotBlank @Size(max = 4) String scheduledArrivalCode4,
        @NotBlank String origin,
        @NotBlank String destination,
        @NotNull FlightStatus status
) {
}
