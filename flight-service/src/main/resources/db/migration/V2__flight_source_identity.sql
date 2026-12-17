ALTER TABLE flight_instance ADD COLUMN source_system VARCHAR(80);
ALTER TABLE flight_instance ADD COLUMN external_flight_id VARCHAR(128);

ALTER TABLE flight_instance ADD CONSTRAINT chk_flight_external_identity
    CHECK ((source_system IS NULL AND external_flight_id IS NULL)
        OR (source_system IS NOT NULL AND external_flight_id IS NOT NULL));
ALTER TABLE flight_instance ADD CONSTRAINT uq_flight_external_identity UNIQUE (source_system, external_flight_id);

CREATE TABLE flight_source_record (
    source_batch VARCHAR(128) NOT NULL,
    source_record_id VARCHAR(128) NOT NULL,
    flight_id UUID NOT NULL REFERENCES flight_instance(id),
    PRIMARY KEY (source_batch, source_record_id)
);

INSERT INTO flight_source_record(source_batch, source_record_id, flight_id)
SELECT source_batch, source_record_id, id FROM flight_instance;

CREATE INDEX idx_flight_source_record_flight ON flight_source_record(flight_id);

CREATE TABLE flight_import_guard (id INTEGER PRIMARY KEY CHECK (id = 1));
INSERT INTO flight_import_guard(id) VALUES (1);
