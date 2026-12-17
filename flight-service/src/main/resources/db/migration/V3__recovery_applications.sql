ALTER TABLE flight_instance ADD COLUMN recovery_departure TIMESTAMP WITH TIME ZONE;

CREATE TABLE flight_recovery_application (
    case_id UUID PRIMARY KEY,
    artifact_version UUID NOT NULL,
    command_hash VARCHAR(64) NOT NULL,
    applied_flights INTEGER NOT NULL,
    applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE flight_recovery_change (
    flight_id UUID NOT NULL REFERENCES flight_instance(id),
    version BIGINT NOT NULL,
    case_id UUID NOT NULL REFERENCES flight_recovery_application(case_id),
    previous_departure TIMESTAMP WITH TIME ZONE NOT NULL,
    recovery_departure TIMESTAMP WITH TIME ZONE NOT NULL,
    actor VARCHAR(128) NOT NULL,
    PRIMARY KEY (flight_id, version)
);
