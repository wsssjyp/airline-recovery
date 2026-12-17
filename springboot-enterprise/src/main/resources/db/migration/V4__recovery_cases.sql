CREATE TABLE recovery_case (
    id UUID PRIMARY KEY,
    batch_id UUID NOT NULL,
    airport VARCHAR(4) NOT NULL,
    zone_id VARCHAR(32) NOT NULL,
    closure_start TIMESTAMP NOT NULL,
    closure_end TIMESTAMP NOT NULL,
    flight_hash VARCHAR(64) NOT NULL,
    weather_hash VARCHAR(64) NOT NULL,
    airport_hash VARCHAR(64) NOT NULL,
    model_hash VARCHAR(64) NOT NULL,
    dqn_job UUID UNIQUE NOT NULL REFERENCES analytics_job(id),
    fifo_job UUID UNIQUE NOT NULL REFERENCES analytics_job(id),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CHECK (closure_end > closure_start)
);

CREATE TABLE recovery_review (
    id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES recovery_case(id),
    job_id UUID NOT NULL REFERENCES analytics_job(id),
    artifact_version UUID NOT NULL,
    outcome VARCHAR(16) NOT NULL CHECK (outcome IN ('confirmed', 'rejected')),
    reviewer VARCHAR(100) NOT NULL,
    note VARCHAR(2000) NOT NULL,
    reviewed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE INDEX idx_recovery_review_case ON recovery_review(case_id, reviewed_at);
