CREATE TABLE recovery_application_event (
    event_id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES recovery_case(id),
    received_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE recovery_flight_adjustment (
    flight_id UUID PRIMARY KEY,
    flight_version BIGINT NOT NULL,
    case_id UUID NOT NULL REFERENCES recovery_case(id),
    artifact_version UUID NOT NULL,
    recovery_departure TIMESTAMP WITH TIME ZONE NOT NULL,
    applied_at TIMESTAMP WITH TIME ZONE NOT NULL
);
