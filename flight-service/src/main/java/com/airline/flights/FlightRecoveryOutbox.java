package com.airline.flights;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

@Repository
class FlightRecoveryOutbox {
    private final JdbcClient jdbc;

    FlightRecoveryOutbox(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    record Delivery(UUID caseId, UUID token, long attempt) {}
    record Adjustment(UUID flightId, long version, OffsetDateTime recoveryDeparture) {}
    record Event(UUID eventId, UUID caseId, UUID artifactVersion, OffsetDateTime appliedAt, List<Adjustment> adjustments) {}

    @Transactional
    Optional<Delivery> claim() {
        var claimed = jdbc.sql("""
                SELECT case_id, attempts FROM flight_recovery_outbox
                WHERE delivered_at IS NULL AND next_attempt <= CURRENT_TIMESTAMP
                    AND (lease_until IS NULL OR lease_until <= CURRENT_TIMESTAMP)
                ORDER BY next_attempt, case_id
                LIMIT 1 FOR UPDATE SKIP LOCKED
                """).query((row, index) -> new Delivery(row.getObject("case_id", UUID.class), UUID.randomUUID(),
                row.getLong("attempts") + 1)).optional();
        claimed.ifPresent(delivery -> jdbc.sql("""
                UPDATE flight_recovery_outbox SET attempts = ?, lease_token = ?,
                    lease_until = CURRENT_TIMESTAMP + INTERVAL '30' SECOND
                WHERE case_id = ?
                """).params(delivery.attempt(), delivery.token(), delivery.caseId()).update());
        return claimed;
    }

    Event event(UUID caseId) {
        var changes = jdbc.sql("""
                SELECT flight_id, version, recovery_departure FROM flight_recovery_change
                WHERE case_id = ? ORDER BY flight_id
                """).param(caseId).query((row, index) -> new Adjustment(row.getObject("flight_id", UUID.class),
                row.getLong("version"), row.getObject("recovery_departure", OffsetDateTime.class))).list();
        return jdbc.sql("SELECT artifact_version, applied_at FROM flight_recovery_application WHERE case_id = ?")
                .param(caseId).query((row, index) -> new Event(caseId, caseId, row.getObject("artifact_version", UUID.class),
                        row.getObject("applied_at", OffsetDateTime.class), changes)).single();
    }

    void delivered(Delivery delivery) {
        jdbc.sql("""
                UPDATE flight_recovery_outbox SET delivered_at = CURRENT_TIMESTAMP, lease_until = NULL,
                    lease_token = NULL, last_error = NULL
                WHERE case_id = ? AND lease_token = ?
                """).params(delivery.caseId(), delivery.token()).update();
    }

    void retry(Delivery delivery, String error) {
        long seconds = Math.min(60, 1L << Math.min(delivery.attempt(), 6));
        OffsetDateTime retryAt = jdbc.sql("SELECT CURRENT_TIMESTAMP").query(OffsetDateTime.class).single()
                .plusSeconds(seconds);
        jdbc.sql("""
                UPDATE flight_recovery_outbox SET next_attempt = ?,
                    lease_until = NULL, lease_token = NULL, last_error = ?
                WHERE case_id = ? AND lease_token = ?
                """).params(retryAt, error, delivery.caseId(), delivery.token()).update();
    }
}
