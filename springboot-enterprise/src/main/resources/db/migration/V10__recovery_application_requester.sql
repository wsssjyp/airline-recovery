CREATE TABLE recovery_application_request (
    case_id UUID PRIMARY KEY REFERENCES recovery_case(id),
    artifact_version UUID NOT NULL,
    requested_by VARCHAR(255) NOT NULL,
    requested_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
