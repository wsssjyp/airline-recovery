package com.airline.platform.domain.flight.dto;

import com.airline.platform.domain.flight.entity.FlightStatus;

import java.time.Instant;

public record FlightResponse(
        String flightNumber,
        String aircraftType,
        String flightType,
        String scheduledDepartureCode4,
        String scheduledDepartureCode3,
        String actualDepartureCode4,
        String scheduledArrivalCode4,
        String actualArrivalCode4,
        String origin,
        String destination,
        FlightStatus status,
        Instant createdAt,
        Instant updatedAt
) {
}
