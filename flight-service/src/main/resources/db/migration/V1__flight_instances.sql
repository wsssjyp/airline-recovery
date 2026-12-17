CREATE TABLE flight_instance (
    id UUID PRIMARY KEY,
    source_batch VARCHAR(128) NOT NULL,
    source_record_id VARCHAR(128) NOT NULL,
    flight_number VARCHAR(128) NOT NULL,
    departure_airport VARCHAR(4) NOT NULL,
    arrival_airport VARCHAR(4) NOT NULL,
    operating_date DATE NOT NULL,
    scheduled_departure TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'SCHEDULED',
    version BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_batch, source_record_id),
    CHECK (status IN ('SCHEDULED', 'ON_TIME', 'DELAYED', 'CANCELLED', 'DEPARTED', 'LANDED'))
);

CREATE INDEX idx_flight_instance_departure ON flight_instance(departure_airport, operating_date, scheduled_departure, id);
CREATE INDEX idx_flight_instance_date ON flight_instance(operating_date, scheduled_departure, id);

CREATE TABLE flight_status_change (
    flight_id UUID NOT NULL REFERENCES flight_instance(id),
    version BIGINT NOT NULL,
    previous_status VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    actor VARCHAR(128) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    changed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (flight_id, version)
);
