package com.airline.flights;

import com.airline.flights.FlightInstance.FlightPage;
import com.airline.flights.FlightInstance.ImportFlight;
import com.airline.flights.FlightInstance.ImportRequest;
import com.airline.flights.FlightInstance.ImportResult;
import com.airline.flights.FlightInstance.SourceRecord;
import com.airline.flights.FlightInstance.Status;
import com.airline.flights.FlightInstance.StatusChange;
import com.airline.flights.FlightInstance.StatusRequest;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;

@Service
class FlightInstances {
    static final RowMapper<FlightInstance> FLIGHT = (row, index) -> new FlightInstance(
            row.getObject("id", UUID.class), row.getString("source_batch"), row.getString("source_record_id"),
            row.getString("flight_number"), row.getString("departure_airport"), row.getString("arrival_airport"),
            row.getObject("operating_date", LocalDate.class), row.getObject("scheduled_departure", OffsetDateTime.class),
            Status.valueOf(row.getString("status")), row.getLong("version"),
            row.getString("source_system"), row.getString("external_flight_id"),
            row.getObject("recovery_departure", OffsetDateTime.class));

    private final JdbcClient jdbc;

    FlightInstances(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    @Transactional
    ImportResult importBatch(ImportRequest request) {
        // A batch may attach identities to old records while another batch tries to create them.
        jdbc.sql("SELECT id FROM flight_import_guard WHERE id = 1 FOR UPDATE").query(Integer.class).single();
        int created = 0;
        for (ImportFlight row : request.flights()) {
            created += importFlight(request.sourceBatch(), request.sourceSystem(), row);
        }
        return new ImportResult(created, request.flights().size() - created);
    }

    private int importFlight(String batch, String sourceSystem, ImportFlight row) {
        String externalId = row.externalFlightId();
        if (externalId != null && (sourceSystem == null || externalId.isBlank())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "An external flight ID requires a source system");
        }
        LocalDate operatingDate = row.scheduledDeparture().toLocalDate();
        OffsetDateTime departure = row.scheduledDeparture().withOffsetSameInstant(ZoneOffset.UTC)
                .truncatedTo(ChronoUnit.MICROS);
        FlightInstance fromBatch = jdbc.sql("""
                SELECT f.* FROM flight_source_record s JOIN flight_instance f ON f.id = s.flight_id
                WHERE s.source_batch = ? AND s.source_record_id = ?
                """).params(batch, row.sourceRecordId()).query(FLIGHT).optional().orElse(null);
        FlightInstance fromSource = externalId == null ? null : jdbc.sql("""
                SELECT * FROM flight_instance WHERE source_system = ? AND external_flight_id = ?
                """).params(sourceSystem, externalId).query(FLIGHT).optional().orElse(null);
        if (fromBatch != null && fromSource != null && !fromBatch.id().equals(fromSource.id())) {
            throw importConflict(row, "Batch record and external identity point to different flight instances");
        }

        FlightInstance existing = fromBatch == null ? fromSource : fromBatch;
        if (existing != null) {
            verifyImport(existing, row, operatingDate, departure);
            attachIdentity(existing, row, sourceSystem);
            if (fromBatch == null) {
                addSourceRecord(batch, row.sourceRecordId(), existing.id());
            }
            return 0;
        }
        UUID id = UUID.randomUUID();
        jdbc.sql("""
                INSERT INTO flight_instance(id, source_batch, source_record_id, flight_number, departure_airport,
                                            arrival_airport, operating_date, scheduled_departure,
                                            source_system, external_flight_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """).params(id, batch, row.sourceRecordId(), row.flightNumber(), row.departureAirport(),
                        row.arrivalAirport(), operatingDate, departure, externalId == null ? null : sourceSystem,
                        externalId)
                .update();
        addSourceRecord(batch, row.sourceRecordId(), id);
        return 1;
    }

    private void verifyImport(FlightInstance existing, ImportFlight row, LocalDate operatingDate,
                              OffsetDateTime departure) {
        if (!existing.flightNumber().equals(row.flightNumber())
                || !existing.departureAirport().equals(row.departureAirport())
                || !existing.arrivalAirport().equals(row.arrivalAirport())
                || !existing.operatingDate().equals(operatingDate)
                || !existing.scheduledDeparture().isEqual(departure)) {
            throw importConflict(row, "Flight identity already has different planned data");
        }
    }

    private void attachIdentity(FlightInstance existing, ImportFlight row, String sourceSystem) {
        String externalId = row.externalFlightId();
        if (externalId == null) {
            return;
        }
        if (existing.externalFlightId() == null) {
            jdbc.sql("UPDATE flight_instance SET source_system = ?, external_flight_id = ? WHERE id = ?")
                    .params(sourceSystem, externalId, existing.id()).update();
        } else if (!sourceSystem.equals(existing.sourceSystem()) || !externalId.equals(existing.externalFlightId())) {
            throw importConflict(row, "Flight instance already has a different external identity");
        }
    }

    private void addSourceRecord(String batch, String recordId, UUID id) {
        jdbc.sql("INSERT INTO flight_source_record(source_batch, source_record_id, flight_id) VALUES (?, ?, ?)")
                .params(batch, recordId, id).update();
    }

    private static ResponseStatusException importConflict(ImportFlight row, String reason) {
        return new ResponseStatusException(HttpStatus.CONFLICT, reason + ": " + row.sourceRecordId());
    }

    FlightPage list(String departureAirport, LocalDate operatingDate, Status status, int page, int size) {
        var query = new StringBuilder("SELECT * FROM flight_instance WHERE 1 = 1");
        if (departureAirport != null) {
            query.append(" AND departure_airport = :airport");
        }
        if (operatingDate != null) {
            query.append(" AND operating_date = :date");
        }
        if (status != null) {
            query.append(" AND status = :status");
        }
        query.append(" ORDER BY scheduled_departure, id LIMIT :limit OFFSET :offset");
        var statement = jdbc.sql(query.toString()).param("limit", size + 1).param("offset", (long) page * size);
        if (departureAirport != null) {
            statement.param("airport", departureAirport);
        }
        if (operatingDate != null) {
            statement.param("date", operatingDate);
        }
        if (status != null) {
            statement.param("status", status.name());
        }
        List<FlightInstance> rows = statement.query(FLIGHT).list();
        boolean hasNext = rows.size() > size;
        return new FlightPage(hasNext ? rows.subList(0, size) : rows, page, size, hasNext);
    }

    FlightInstance get(UUID id) {
        return jdbc.sql("SELECT * FROM flight_instance WHERE id = ?").param(id).query(FLIGHT).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Flight instance not found"));
    }

    List<SourceRecord> sources(UUID id) {
        get(id);
        return jdbc.sql("""
                SELECT source_batch, source_record_id FROM flight_source_record WHERE flight_id = ?
                ORDER BY source_batch, source_record_id
                """).param(id).query((row, index) -> new SourceRecord(row.getString("source_batch"),
                        row.getString("source_record_id"))).list();
    }

    @Transactional
    FlightInstance updateStatus(UUID id, StatusRequest request, String actor) {
        FlightInstance current = get(id);
        if (current.version() != request.expectedVersion()) {
            throw versionConflict();
        }
        if (current.status() == request.status()) {
            return current;
        }
        int updated = jdbc.sql("""
                UPDATE flight_instance SET status = ?, version = version + 1
                WHERE id = ? AND version = ?
                """).params(request.status().name(), id, request.expectedVersion()).update();
        if (updated == 0) {
            throw versionConflict();
        }
        jdbc.sql("""
                INSERT INTO flight_status_change(flight_id, version, previous_status, status, actor, reason)
                VALUES (?, ?, ?, ?, ?, ?)
                """).params(id, current.version() + 1, current.status().name(), request.status().name(),
                        actor, request.reason().strip()).update();
        return get(id);
    }

    List<StatusChange> history(UUID id) {
        get(id);
        return jdbc.sql("SELECT * FROM flight_status_change WHERE flight_id = ? ORDER BY version")
                .param(id).query((row, index) -> new StatusChange(row.getLong("version"),
                        Status.valueOf(row.getString("previous_status")), Status.valueOf(row.getString("status")),
                        row.getString("actor"), row.getString("reason"),
                        row.getObject("changed_at", OffsetDateTime.class))).list();
    }

    private static ResponseStatusException versionConflict() {
        return new ResponseStatusException(HttpStatus.CONFLICT, "Flight instance version changed");
    }
}
