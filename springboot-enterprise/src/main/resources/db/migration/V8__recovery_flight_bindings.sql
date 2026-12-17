CREATE TABLE recovery_case_flight (
    case_id UUID NOT NULL REFERENCES recovery_case(id),
    record_id VARCHAR(128) NOT NULL,
    flight_id UUID NOT NULL,
    flight_version BIGINT NOT NULL,
    PRIMARY KEY (case_id, record_id),
    UNIQUE (case_id, flight_id)
);

CREATE TABLE recovery_case_application (
    case_id UUID PRIMARY KEY REFERENCES recovery_case(id),
    artifact_version UUID NOT NULL,
    applied_flights INTEGER NOT NULL,
    applied_at TIMESTAMP WITH TIME ZONE NOT NULL
);
