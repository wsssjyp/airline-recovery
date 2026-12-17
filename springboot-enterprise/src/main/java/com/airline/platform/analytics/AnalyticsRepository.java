package com.airline.platform.analytics;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Duration;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

import static com.airline.platform.analytics.AnalyticsJob.*;

@Repository
class AnalyticsRepository {

    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final AnalyticsOptions options;
    private final AnalyticsSignals signals;

    AnalyticsRepository(JdbcTemplate jdbc, PlatformTransactionManager manager, AnalyticsOptions options, AnalyticsSignals signals) {
        this.jdbc = jdbc;
        this.transactions = new TransactionTemplate(manager);
        this.options = options;
        this.signals = signals;
    }

    UUID activeBatch() {
        return jdbc.queryForObject("SELECT active_batch FROM analytics_workspace WHERE id = 1", UUID.class);
    }

    UUID activateBatch(UUID expected, UUID batch, String key, List<Step> steps) {
        return transactions.execute(tx -> {
            lockWorkspace();
            requireActiveBatch(expected);
            requireCapacity(steps.size());
            jdbc.update("UPDATE analytics_workspace SET active_batch = ? WHERE id = 1", batch);
            return steps.isEmpty() ? null : insertJob(batch, "batch", key, steps);
        });
    }

    Submission submitStops(UUID expected, UUID batch, String key, List<Step> steps) {
        return transactions.execute(tx -> {
            lockWorkspace();
            requireActiveBatch(expected);
            List<UUID> existing = jdbc.queryForList(
                    "SELECT id FROM analytics_job WHERE idempotency_key = ?", UUID.class, key);
            if (!existing.isEmpty()) {
                return new Submission(existing.get(0), true);
            }
            requireCapacity(steps.size());
            return new Submission(insertJob(batch, "stops", key, steps), false);
        });
    }

    private UUID insertJob(UUID batch, String kind, String key, List<Step> steps) {
        return insertJob(batch, kind, key, steps, options.modelVersion(), WorkerPool.general);
    }

    ReplayJobs submitReplay(UUID caseId, UUID batch, LocalDateTime start, LocalDateTime end,
                            String modelVersion, String baselineVersion) {
        return submitReplay(caseId, batch, start, end, modelVersion, baselineVersion, RecoveryStrategy.LEGACY);
    }

    ReplayJobs submitReplay(UUID caseId, UUID batch, LocalDateTime start, LocalDateTime end,
                            String modelVersion, String baselineVersion, List<RecoveryStrategy> strategies) {
        return transactions.execute(tx -> {
            lockWorkspace();
            requireCapacity(strategies.size());
            var step = List.of(new Step(Operation.recover, start.toLocalDate(), start, end, null));
            var ids = new java.util.EnumMap<RecoveryStrategy, UUID>(RecoveryStrategy.class);
            for (var method : strategies) {
                ids.put(method, insertJob(batch, "stops", "case:" + caseId + ":" + method.name(), step,
                        method.version(modelVersion, baselineVersion), method.pool));
            }
            return new ReplayJobs(Map.copyOf(ids));
        });
    }

    QueueLoad queueLoad() {
        long pending = jdbc.queryForObject("""
                SELECT COUNT(*) FROM analytics_step s
                WHERE s.status IN ('queued', 'running')
                  AND NOT EXISTS (
                    SELECT 1 FROM analytics_step previous
                    WHERE previous.job_id = s.job_id AND previous.position = s.prerequisite
                      AND previous.status = 'failed')
                """, Long.class);
        return new QueueLoad(pending, options.maxPendingSteps());
    }

    void requireCapacity(int steps) {
        if (steps > 0) {
            var load = queueLoad();
            if (load.pendingSteps() + steps > load.maxPendingSteps()) {
                throw new QueueFull(load, steps);
            }
        }
    }

    private UUID insertJob(UUID batch, String kind, String key, List<Step> steps, String version, WorkerPool pool) {
        UUID id = UUID.randomUUID();
        jdbc.update("""
                INSERT INTO analytics_job(id, batch_id, kind, model_version, idempotency_key)
                VALUES (?, ?, ?, ?, ?)
                """, id, batch, kind, version, key);
        for (int index = 0; index < steps.size(); index++) {
            Step step = steps.get(index);
            jdbc.update("""
                    INSERT INTO analytics_step(job_id, position, operation, target_date, start_at, end_at, prerequisite, worker_pool)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, id, index, step.operation().name(), step.date(), step.start(), step.end(), step.prerequisite(), pool.name());
        }
        signals.publish(pool, 0);
        return id;
    }

    private static final String READY = """
             FROM analytics_step s
             WHERE ((s.status = 'queued' AND s.available_at <= CURRENT_TIMESTAMP)
                 OR (s.status = 'running' AND s.lease_until <= CURRENT_TIMESTAMP))
               AND (s.prerequisite IS NULL OR EXISTS (
                   SELECT 1 FROM analytics_step previous WHERE previous.job_id = s.job_id
                     AND previous.position = s.prerequisite AND previous.status = 'completed'))
            """;

    List<WorkerPool> duePools() {
        return jdbc.query("SELECT DISTINCT s.worker_pool " + READY,
                (rs, row) -> WorkerPool.valueOf(rs.getString(1)));
    }

    Optional<Lease> claim() {
        return claim(WorkerPool.general, WorkerPool.baseline);
    }

    Optional<Lease> claim(WorkerPool pool) {
        return claim(pool, pool);
    }

    private Optional<Lease> claim(WorkerPool first, WorkerPool last) {
        return transactions.execute(tx -> {
            List<Candidate> ready = jdbc.query("SELECT s.* " + READY + """
                    AND s.worker_pool IN (?, ?)
                    ORDER BY s.available_at, s.job_id, s.position
                    LIMIT 1 FOR UPDATE SKIP LOCKED
                    """, (rs, n) -> new Candidate(
                    rs.getObject("job_id", UUID.class), rs.getInt("position"), step(rs), WorkerPool.valueOf(rs.getString("worker_pool")),
                    rs.getInt("attempts"), rs.getObject("available_at", OffsetDateTime.class),
                    rs.getObject("lease_until", OffsetDateTime.class)), first.name(), last.name());
            if (ready.isEmpty()) {
                return Optional.empty();
            }
            Candidate candidate = ready.get(0);
            if (candidate.attempts() >= options.maxAttempts()) {
                jdbc.update("""
                        UPDATE analytics_step SET status = 'failed', lease_until = NULL,
                            lease_token = NULL, error_code = 'lease_expired'
                        WHERE job_id = ? AND position = ?
                        """, candidate.jobId(), candidate.position());
                signals.publish(candidate.pool(), 0);
                return Optional.empty();
            }
            OffsetDateTime now = now();
            UUID token = UUID.randomUUID();
            jdbc.update("""
                    UPDATE analytics_step SET status = 'running', attempts = attempts + 1,
                        lease_until = ?, lease_token = ?, error_code = NULL
                    WHERE job_id = ? AND position = ?
                    """, now.plus(options.lease()), token, candidate.jobId(), candidate.position());
            Duration wait = Duration.between(
                    candidate.leaseUntil() == null ? candidate.availableAt() : candidate.leaseUntil(), now);
            return jdbc.query("""
                    SELECT j.batch_id, j.request_order, j.model_version, c.method
                    FROM analytics_job j LEFT JOIN recovery_candidate c ON c.job_id = j.id WHERE j.id = ?
                    """, (rs, n) -> new Lease(candidate.jobId(), rs.getObject("batch_id", UUID.class),
                    rs.getLong("request_order"), rs.getString("model_version"), candidate.position(),
                    candidate.step(), candidate.pool(), candidate.attempts() + 1, token, wait,
                    rs.getString("method") == null ? null : RecoveryStrategy.valueOf(rs.getString("method"))),
                    candidate.jobId()).stream().findFirst();
        });
    }

    boolean renew(Lease lease) {
        return updateOwned(lease, "lease_until = ?", now().plus(options.lease()));
    }

    boolean fail(Lease lease, String error, boolean retryable) {
        boolean retry = retryable && lease.attempts() < options.maxAttempts();
        return Boolean.TRUE.equals(transactions.execute(tx -> {
            boolean owned = updateOwned(lease, """
                    status = ?, available_at = ?, lease_until = NULL, lease_token = NULL, error_code = ?
                    """, retry ? "queued" : "failed", now().plus(options.retryDelay()), error);
            if (owned && retry) signals.publish(lease.pool(), options.retryDelay().toMillis());
            return owned;
        }));
    }

    boolean complete(Lease lease, Publication publication) {
        return Boolean.TRUE.equals(transactions.execute(tx -> {
            boolean owned = updateOwned(lease, """
                    status = 'completed', lease_until = NULL, lease_token = NULL, artifact_token = ?
                    """, publication == null ? lease.token() : null);
            if (owned && publication == null) {
                int released = jdbc.update("""
                        UPDATE analytics_step SET available_at = CURRENT_TIMESTAMP
                        WHERE job_id = ? AND prerequisite = ? AND status = 'queued'
                        """, lease.jobId(), lease.position());
                if (released > 0) signals.publish(lease.pool(), 0);
            }
            if (owned && publication != null) {
                publish(lease, publication);
            }
            return owned;
        }));
    }

    private boolean updateOwned(Lease lease, String changes, Object... values) {
        Object[] parameters = new Object[values.length + 3];
        System.arraycopy(values, 0, parameters, 0, values.length);
        parameters[values.length] = lease.jobId();
        parameters[values.length + 1] = lease.position();
        parameters[values.length + 2] = lease.token();
        return jdbc.update("UPDATE analytics_step SET " + changes + """
                 WHERE job_id = ? AND position = ? AND lease_token = ?
                   AND status = 'running' AND lease_until > CURRENT_TIMESTAMP
                """, parameters) == 1;
    }

    Artifact prerequisiteArtifact(Lease lease) {
        return jdbc.queryForObject("""
                SELECT job_id, position AS step_position, artifact_token FROM analytics_step
                WHERE job_id = ? AND position = ? AND status = 'completed'
                """, (rs, n) -> artifact(rs), lease.jobId(), lease.step().prerequisite());
    }

    Optional<Artifact> result(UUID batch, String key) {
        return jdbc.query("""
                SELECT job_id, step_position, artifact_token FROM analytics_result
                WHERE batch_id = ? AND result_key = ?
                """, (rs, n) -> artifact(rs), batch, key).stream().findFirst();
    }

    Optional<Artifact> latestSchedule(UUID batch) {
        return jdbc.query("""
                SELECT job_id, step_position, artifact_token FROM analytics_result
                WHERE batch_id = ? AND result_key LIKE 'recovery:%'
                ORDER BY request_order DESC, result_key DESC LIMIT 1
                """, (rs, n) -> artifact(rs), batch).stream().findFirst();
    }

    Optional<Artifact> publishedVersion(UUID jobId, int position, LocalDate date) {
        return jdbc.query("""
                SELECT computed.job_id, computed.position AS step_position, computed.artifact_token
                FROM analytics_step computed JOIN analytics_step published
                  ON published.job_id = computed.job_id AND published.prerequisite = computed.position
                WHERE computed.job_id = ? AND computed.position = ? AND computed.target_date = ?
                  AND computed.operation = 'recover' AND published.operation = 'publish_recovery'
                  AND published.status = 'completed'
                """, (rs, n) -> artifact(rs), jobId, position, date).stream().findFirst();
    }

    Optional<ReplayArtifact> replayArtifact(UUID jobId) {
        return jdbc.query("""
                SELECT s.job_id, s.position AS step_position, s.artifact_token, j.model_version
                FROM analytics_step s JOIN analytics_job j ON j.id = s.job_id
                WHERE s.job_id = ? AND s.position = 0 AND s.status = 'completed'
                """, (rs, n) -> new ReplayArtifact(artifact(rs), rs.getString("model_version")), jobId)
                .stream().findFirst();
    }

    record ReplayArtifact(Artifact artifact, String version) {}

    List<ReplayState> replayStates(UUID caseId) {
        return jdbc.query("""
                SELECT c.method, s.job_id, s.status, s.artifact_token, j.model_version
                FROM recovery_candidate c JOIN analytics_job j ON j.id = c.job_id
                JOIN analytics_step s ON s.job_id = c.job_id AND s.position = 0
                WHERE c.case_id = ? ORDER BY c.ordinal_no
                """, (rs, n) -> new ReplayState(rs.getObject("job_id", UUID.class), rs.getString("status"),
                rs.getObject("artifact_token", UUID.class), rs.getString("model_version"),
                RecoveryStrategy.valueOf(rs.getString("method"))), caseId);
    }

    record ReplayState(UUID jobId, String status, UUID artifactVersion, String version, RecoveryStrategy method) {}

    String generatorVersion(UUID jobId) {
        return jdbc.queryForObject("SELECT model_version FROM analytics_job WHERE id = ?", String.class, jobId);
    }

    Optional<Status> status(UUID id) {
        List<StepStatus> steps = jdbc.query("""
                SELECT s.position, s.operation, s.target_date, s.status, s.attempts, s.error_code,
                       previous.status AS prerequisite_status
                FROM analytics_step s LEFT JOIN analytics_step previous
                  ON previous.job_id = s.job_id AND previous.position = s.prerequisite
                WHERE s.job_id = ? ORDER BY s.position
                """, (rs, n) -> {
            String status = "failed".equals(rs.getString("prerequisite_status")) ? "skipped" : rs.getString("status");
            return new StepStatus(rs.getInt("position"), Operation.valueOf(rs.getString("operation")),
                    rs.getObject("target_date", LocalDate.class), status, rs.getInt("attempts"),
                    rs.getString("error_code"));
        }, id);
        if (steps.isEmpty()) {
            return Optional.empty();
        }
        if (steps.stream().anyMatch(step -> step.status().equals("running"))) {
            return Optional.of(new Status(id, "running", statusMessage("running"), steps));
        }
        if (steps.stream().anyMatch(step -> step.status().equals("queued"))) {
            return Optional.of(new Status(id, "queued", statusMessage("queued"), steps));
        }
        if (steps.stream().anyMatch(step -> step.status().equals("failed"))) {
            return Optional.of(new Status(id, "failed", statusMessage("failed"), steps));
        }
        return Optional.of(new Status(id, "completed", statusMessage("completed"), steps));
    }

    private void publish(Lease lease, Publication publication) {
        lockWorkspace();
        Artifact artifact = publication.artifact();
        int updated = jdbc.update("""
                UPDATE analytics_result SET request_order = ?, job_id = ?, step_position = ?, artifact_token = ?
                WHERE batch_id = ? AND result_key = ? AND request_order < ?
                """, lease.order(), artifact.jobId(), artifact.position(), artifact.token(),
                lease.batchId(), publication.key(), lease.order());
        if (updated == 0 && result(lease.batchId(), publication.key()).isEmpty()) {
            jdbc.update("""
                    INSERT INTO analytics_result(batch_id, result_key, request_order, job_id, step_position, artifact_token)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """, lease.batchId(), publication.key(), lease.order(), artifact.jobId(), artifact.position(),
                    artifact.token());
        }
    }

    private void requireActiveBatch(UUID expected) {
        if (!Objects.equals(activeBatch(), expected)) {
            throw new ActiveBatchChanged();
        }
    }

    private void lockWorkspace() {
        jdbc.queryForObject("SELECT id FROM analytics_workspace WHERE id = 1 FOR UPDATE", Integer.class);
    }

    private OffsetDateTime now() {
        return jdbc.queryForObject("SELECT CURRENT_TIMESTAMP", OffsetDateTime.class);
    }

    private Step step(ResultSet rs) throws SQLException {
        return new Step(Operation.valueOf(rs.getString("operation")), rs.getObject("target_date", LocalDate.class),
                rs.getObject("start_at", LocalDateTime.class), rs.getObject("end_at", LocalDateTime.class),
                rs.getObject("prerequisite", Integer.class));
    }

    private Artifact artifact(ResultSet rs) throws SQLException {
        return new Artifact(rs.getObject("job_id", UUID.class), rs.getInt("step_position"),
                rs.getObject("artifact_token", UUID.class));
    }

    private record Candidate(UUID jobId, int position, Step step, WorkerPool pool, int attempts,
                             OffsetDateTime availableAt, OffsetDateTime leaseUntil) {}
}
