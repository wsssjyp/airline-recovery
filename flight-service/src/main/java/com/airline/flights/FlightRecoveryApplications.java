package com.airline.flights;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.UUID;

@Service
class FlightRecoveryApplications {
    private final JdbcClient jdbc;
    private final FlightInstances flights;

    FlightRecoveryApplications(JdbcClient jdbc, FlightInstances flights) {
        this.jdbc = jdbc;
        this.flights = flights;
    }

    record Lookup(@NotBlank @Size(max = 128) String sourceBatch,
                  @Pattern(regexp = "[A-Za-z0-9][A-Za-z0-9._-]{0,79}") String sourceSystem,
                  @NotNull @Size(min = 1, max = 1000) List<@NotBlank @Size(max = 128) String> recordIds) {}

    record Match(String recordId, FlightInstance flight) {}

    record Command(@NotNull UUID caseId, @NotNull UUID artifactVersion,
                   @NotNull @Size(min = 1, max = 1000) List<@Valid @NotNull Change> changes) {}

    record Change(@NotNull UUID flightId, @NotNull @Min(0) Long expectedVersion,
                  @NotNull OffsetDateTime recoveryDeparture) {}

    record Receipt(UUID caseId, UUID artifactVersion, int appliedFlights, OffsetDateTime appliedAt) {}

    record History(long version, UUID caseId, UUID artifactVersion, OffsetDateTime previousDeparture,
                   OffsetDateTime recoveryDeparture, String actor, OffsetDateTime appliedAt) {}

    @Transactional(readOnly = true)
    List<Match> lookup(Lookup request) {
        var matches = new LinkedHashMap<String, Match>();
        jdbc.sql("""
                SELECT s.source_record_id AS matched_id, f.*
                FROM flight_source_record s JOIN flight_instance f ON f.id = s.flight_id
                WHERE s.source_batch = :batch AND s.source_record_id IN (:ids)
                """).param("batch", request.sourceBatch()).param("ids", request.recordIds())
                .query((row, index) -> new Match(row.getString("matched_id"), FlightInstances.FLIGHT.mapRow(row, index)))
                .list().forEach(match -> matches.put(match.recordId(), match));
        if (request.sourceSystem() != null) {
            var missing = request.recordIds().stream()
                    .filter(id -> !matches.containsKey(id) && !id.startsWith("row:")).distinct().toList();
            if (!missing.isEmpty()) {
                jdbc.sql("""
                        SELECT * FROM flight_instance WHERE source_system = :source AND external_flight_id IN (:ids)
                        """).param("source", request.sourceSystem()).param("ids", missing)
                        .query(FlightInstances.FLIGHT).list().forEach(flight ->
                                matches.put(flight.externalFlightId(), new Match(flight.externalFlightId(), flight)));
            }
        }
        return List.copyOf(matches.values());
    }

    @Transactional
    Receipt apply(Command command, String actor) {
        List<Change> changes = command.changes().stream()
                .map(change -> new Change(change.flightId(), change.expectedVersion(),
                        change.recoveryDeparture().withOffsetSameInstant(ZoneOffset.UTC).truncatedTo(ChronoUnit.MICROS)))
                .sorted(Comparator.comparing(Change::flightId)).toList();
        if (changes.stream().map(Change::flightId).distinct().count() != changes.size()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "A flight can only appear once in a recovery application");
        }
        String hash = fingerprint(command.artifactVersion(), changes);
        int inserted = jdbc.sql("""
                INSERT INTO flight_recovery_application(case_id, artifact_version, command_hash, applied_flights)
                VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING
                """).params(command.caseId(), command.artifactVersion(), hash, changes.size()).update();
        if (inserted == 1) {
            for (Change change : changes) {
                applyChange(command.caseId(), change, actor);
            }
            jdbc.sql("INSERT INTO flight_recovery_outbox(case_id) VALUES (?)").param(command.caseId()).update();
        } else {
            String existing = jdbc.sql("SELECT command_hash FROM flight_recovery_application WHERE case_id = ?")
                    .param(command.caseId()).query(String.class).single();
            if (!existing.equals(hash)) {
                throw conflict("This recovery case already has a different application");
            }
        }
        return jdbc.sql("SELECT * FROM flight_recovery_application WHERE case_id = ?").param(command.caseId())
                .query((row, index) -> new Receipt(command.caseId(), row.getObject("artifact_version", UUID.class),
                        row.getInt("applied_flights"), row.getObject("applied_at", OffsetDateTime.class))).single();
    }

    private void applyChange(UUID caseId, Change change, String actor) {
        FlightInstance flight = flights.get(change.flightId());
        OffsetDateTime previous = flight.recoveryDeparture() == null ? flight.scheduledDeparture() : flight.recoveryDeparture();
        if (flight.version() != change.expectedVersion()) {
            throw conflict("Flight version changed: " + change.flightId());
        }
        if (change.recoveryDeparture().isBefore(flight.scheduledDeparture())) {
            throw conflict("Recovery departure precedes the original schedule: " + change.flightId());
        }
        int updated = jdbc.sql("""
                UPDATE flight_instance SET recovery_departure = ?, version = version + 1
                WHERE id = ? AND version = ? AND status IN ('SCHEDULED', 'ON_TIME', 'DELAYED')
                """).params(change.recoveryDeparture(), change.flightId(), change.expectedVersion()).update();
        if (updated != 1) {
            throw conflict("Flight version or status changed: " + change.flightId());
        }
        jdbc.sql("""
                INSERT INTO flight_recovery_change(flight_id, version, case_id, previous_departure, recovery_departure, actor)
                VALUES (?, ?, ?, ?, ?, ?)
                """).params(change.flightId(), change.expectedVersion() + 1, caseId, previous,
                        change.recoveryDeparture(), actor).update();
    }

    List<History> history(UUID id) {
        flights.get(id);
        return jdbc.sql("""
                SELECT c.*, a.artifact_version, a.applied_at FROM flight_recovery_change c
                JOIN flight_recovery_application a ON a.case_id = c.case_id
                WHERE c.flight_id = ? ORDER BY c.version
                """).param(id).query((row, index) -> new History(row.getLong("version"),
                        row.getObject("case_id", UUID.class), row.getObject("artifact_version", UUID.class),
                        row.getObject("previous_departure", OffsetDateTime.class),
                        row.getObject("recovery_departure", OffsetDateTime.class), row.getString("actor"),
                        row.getObject("applied_at", OffsetDateTime.class))).list();
    }

    private static String fingerprint(UUID version, List<Change> changes) {
        try {
            var digest = MessageDigest.getInstance("SHA-256");
            digest.update(version.toString().getBytes(StandardCharsets.UTF_8));
            for (Change change : changes) {
                String line = "\n" + change.flightId() + " " + change.expectedVersion() + " " + change.recoveryDeparture();
                digest.update(line.getBytes(StandardCharsets.UTF_8));
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException(failure);
        }
    }

    private static ResponseStatusException conflict(String reason) {
        return new ResponseStatusException(HttpStatus.CONFLICT, reason);
    }
}
