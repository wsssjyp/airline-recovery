ALTER TABLE analytics_step ADD COLUMN worker_pool VARCHAR(16) NOT NULL DEFAULT 'general'
    CHECK (worker_pool IN ('general', 'baseline'));

UPDATE analytics_step SET worker_pool = 'baseline'
WHERE job_id IN (SELECT fifo_job FROM recovery_case);

CREATE INDEX idx_analytics_step_pool_ready ON analytics_step(worker_pool, status, available_at, lease_until);
