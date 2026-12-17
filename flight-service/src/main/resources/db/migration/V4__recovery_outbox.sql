CREATE TABLE flight_recovery_outbox (
    case_id UUID PRIMARY KEY REFERENCES flight_recovery_application(case_id),
    attempts BIGINT NOT NULL DEFAULT 0,
    next_attempt TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    lease_token UUID,
    lease_until TIMESTAMP WITH TIME ZONE,
    delivered_at TIMESTAMP WITH TIME ZONE,
    last_error VARCHAR(80)
);

CREATE INDEX idx_flight_recovery_outbox_pending
    ON flight_recovery_outbox(delivered_at, next_attempt, lease_until);
CREATE INDEX idx_flight_recovery_change_case ON flight_recovery_change(case_id);

INSERT INTO flight_recovery_outbox(case_id) SELECT case_id FROM flight_recovery_application;
