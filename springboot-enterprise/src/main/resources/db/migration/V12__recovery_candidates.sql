CREATE TABLE recovery_candidate (
    case_id UUID NOT NULL REFERENCES recovery_case(id),
    method VARCHAR(32) NOT NULL,
    job_id UUID NOT NULL UNIQUE REFERENCES analytics_job(id),
    ordinal_no INTEGER NOT NULL,
    PRIMARY KEY (case_id, method),
    UNIQUE (case_id, ordinal_no)
);

INSERT INTO recovery_candidate(case_id, method, job_id, ordinal_no)
SELECT id, 'dqn', dqn_job, 0 FROM recovery_case;
INSERT INTO recovery_candidate(case_id, method, job_id, ordinal_no)
SELECT id, 'fifo', fifo_job, 1 FROM recovery_case;
