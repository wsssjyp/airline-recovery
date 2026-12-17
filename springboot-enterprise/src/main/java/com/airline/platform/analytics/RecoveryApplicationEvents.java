package com.airline.platform.analytics;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.OffsetDateTime;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
class RecoveryApplicationEvents {
    private final JdbcClient jdbc;
    private final RecoveryCases recovery;

    RecoveryApplicationEvents(JdbcClient jdbc, RecoveryCases recovery) {
        this.jdbc = jdbc;
        this.recovery = recovery;
    }

    record Event(@NotNull UUID eventId, @NotNull UUID caseId, @NotNull UUID artifactVersion,
                 @NotNull OffsetDateTime appliedAt, @NotNull @Size(min = 1, max = 1000)
                 List<@Valid @NotNull Adjustment> adjustments) {}

    record Adjustment(@NotNull UUID flightId, @NotNull @Positive Long version, @NotNull OffsetDateTime recoveryDeparture) {}

    record Projection(UUID flightId, long version, UUID caseId, UUID artifactVersion,
                      OffsetDateTime recoveryDeparture, OffsetDateTime appliedAt) {}

    @Transactional
    void receive(Event event) {
        if (!event.eventId().equals(event.caseId())) {
            throw conflict("应用事件标识与案例不一致");
        }
        boolean approved = jdbc.sql("""
                SELECT 1 FROM recovery_review
                WHERE case_id = ? AND artifact_version = ? AND outcome = 'confirmed'
                """).params(event.caseId(), event.artifactVersion()).query(Integer.class).optional().isPresent();
        if (!approved) {
            throw conflict("应用事件没有对应的已确认方案");
        }
        int inserted = jdbc.sql("""
                INSERT INTO recovery_application_event(event_id, case_id) VALUES (?, ?) ON CONFLICT DO NOTHING
                """).params(event.eventId(), event.caseId()).update();
        if (inserted == 0) {
            return;
        }
        var versions = recovery.bindings(event.caseId()).stream()
                .collect(Collectors.toMap(RecoveryCases.Binding::flightId, RecoveryCases.Binding::version));
        if (versions.size() != event.adjustments().size()
                || event.adjustments().stream().map(Adjustment::flightId).distinct().count() != versions.size()) {
            throw conflict("应用事件的航班清单与案例不一致");
        }
        for (Adjustment change : event.adjustments()) {
            Long version = versions.get(change.flightId());
            if (version == null || change.version() - 1 != version) {
                throw conflict("应用事件的航班版本与案例不一致");
            }
        }
        jdbc.sql("""
                INSERT INTO recovery_case_application(case_id, artifact_version, applied_flights, applied_at)
                VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING
                """).params(event.caseId(), event.artifactVersion(), event.adjustments().size(), event.appliedAt()).update();
        var receipt = recovery.application(event.caseId()).orElseThrow();
        if (!receipt.artifactVersion().equals(event.artifactVersion())
                || receipt.appliedFlights() != event.adjustments().size()
                || !receipt.appliedAt().isEqual(event.appliedAt())) {
            throw conflict("应用事件与已保存的回执不一致");
        }
        event.adjustments().stream().sorted(Comparator.comparing(Adjustment::flightId))
                .forEach(change -> project(event, change));
    }

    private void project(Event event, Adjustment change) {
        int inserted = jdbc.sql("""
                INSERT INTO recovery_flight_adjustment
                    (flight_id, flight_version, case_id, artifact_version, recovery_departure, applied_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
                """).params(change.flightId(), change.version(), event.caseId(), event.artifactVersion(),
                change.recoveryDeparture(), event.appliedAt()).update();
        if (inserted == 0) {
            jdbc.sql("""
                    UPDATE recovery_flight_adjustment
                    SET flight_version = ?, case_id = ?, artifact_version = ?, recovery_departure = ?, applied_at = ?
                    WHERE flight_id = ? AND flight_version < ?
                    """).params(change.version(), event.caseId(), event.artifactVersion(), change.recoveryDeparture(),
                    event.appliedAt(), change.flightId(), change.version()).update();
        }
    }

    Projection latest(UUID flightId) {
        return jdbc.sql("SELECT * FROM recovery_flight_adjustment WHERE flight_id = ?").param(flightId)
                .query((row, index) -> new Projection(flightId, row.getLong("flight_version"),
                        row.getObject("case_id", UUID.class), row.getObject("artifact_version", UUID.class),
                        row.getObject("recovery_departure", OffsetDateTime.class), row.getObject("applied_at", OffsetDateTime.class)))
                .optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "尚未同步该航班的演练调整"));
    }

    private static ResponseStatusException conflict(String reason) {
        return new ResponseStatusException(HttpStatus.CONFLICT, reason);
    }
}
