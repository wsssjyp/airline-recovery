package com.airline.platform.analytics;

import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import java.time.Duration;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.stream.IntStream;

import static com.airline.platform.analytics.AnalyticsJob.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@Testcontainers(disabledWithoutDocker = true)
class AnalyticsRepositoryTest {

    @Container
    static final PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:16");

    private static final LocalDate DATE = LocalDate.of(2025, 5, 24);
    private static final UUID BATCH = UUID.fromString("95796ef6-1d7f-4710-bc93-d9d084df2663");
    private static final String RESULT = AnalyticsPaths.recoveryKey(DATE);
    private static final List<Step> STEPS = List.of(
            new Step(Operation.recover, DATE, DATE.atTime(8, 0), DATE.atTime(10, 0), null),
            new Step(Operation.publish_recovery, DATE, null, null, 0));
    private static JdbcTemplate jdbc;
    private static JdbcTransactionManager transactionManager;
    private AnalyticsRepository jobs;

    @BeforeAll
    static void migrate() {
        var dataSource = new DriverManagerDataSource(postgres.getJdbcUrl(), postgres.getUsername(), postgres.getPassword());
        Flyway.configure().dataSource(dataSource).load().migrate();
        jdbc = new JdbcTemplate(dataSource);
        transactionManager = new JdbcTransactionManager(dataSource);
    }

    @BeforeEach
    void resetQueue() {
        jdbc.execute("""
                TRUNCATE recovery_application_request, recovery_flight_adjustment, recovery_application_event, recovery_case_application,
                         recovery_case_flight, recovery_review, recovery_candidate, recovery_case,
                         analytics_result, analytics_step, analytics_job
                """);
        jdbc.update("UPDATE analytics_workspace SET active_batch = NULL");
        jobs = workerRepository();
    }

    @Test
    void concurrentDuplicateSubmissionsReuseOneJob() throws Exception {
        var clients = Executors.newFixedThreadPool(8);
        var start = new CountDownLatch(1);
        try {
            var futures = IntStream.range(0, 20).mapToObj(client -> clients.submit(() -> {
                start.await();
                return jobs.submitStops(null, BATCH, "same-request", STEPS);
            })).toList();
            start.countDown();
            var submissions = new java.util.ArrayList<Submission>();
            for (var future : futures) {
                submissions.add(future.get(10, TimeUnit.SECONDS));
            }
            assertThat(submissions).extracting(Submission::id).containsOnly(submissions.get(0).id());
            assertThat(submissions).filteredOn(submission -> !submission.reused()).hasSize(1);
            assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM analytics_job", Integer.class)).isEqualTo(1);
        } finally {
            clients.shutdownNow();
        }
    }

    @Test
    void aSecondWorkerClaimsTheNextStepWhileTheFirstRowIsLocked() throws Exception {
        UUID first = jobs.submitStops(null, BATCH, "first", STEPS).id();
        UUID second = jobs.submitStops(null, BATCH, "second", STEPS).id();
        var client = Executors.newSingleThreadExecutor();
        try {
            new TransactionTemplate(transactionManager).executeWithoutResult(tx -> {
                jdbc.queryForObject("""
                        SELECT position FROM analytics_step WHERE job_id = ? AND position = 0 FOR UPDATE
                        """, Integer.class, first);
                var claim = client.submit(() -> workerRepository().claim().orElseThrow());
                try {
                    assertThat(claim.get(5, TimeUnit.SECONDS).jobId()).isEqualTo(second);
                } catch (Exception e) {
                    throw new AssertionError("Second worker waited on the locked row", e);
                }
            });
            assertThat(jobs.claim().orElseThrow().jobId()).isEqualTo(first);
            assertThat(jobs.claim()).isEmpty();
        } finally {
            client.shutdownNow();
        }
    }

    @Test
    void aBaselineWorkerClaimsAndRetriesItsJobWhileBothGeneralWorkersAreBusy() {
        var firstCase = jobs.submitReplay(UUID.randomUUID(), BATCH, DATE.atTime(8, 0), DATE.atTime(11, 0), "model", "rules");
        var secondCase = jobs.submitReplay(UUID.randomUUID(), BATCH, DATE.atTime(8, 0), DATE.atTime(11, 0), "model", "rules");
        assertThat(List.of(jobs.claim(WorkerPool.general).orElseThrow().jobId(), jobs.claim(WorkerPool.general).orElseThrow().jobId()))
                .containsExactlyInAnyOrder(firstCase.dqn(), secondCase.dqn());
        assertThat(jobs.claim(WorkerPool.general)).isEmpty();

        Lease first = jobs.claim(WorkerPool.baseline).orElseThrow();
        UUID baseline = first.jobId();
        assertThat(baseline).isIn(firstCase.baseline(), secondCase.baseline());
        jobs.claim(WorkerPool.baseline).orElseThrow();
        assertThat(jobs.status(baseline).orElseThrow().status()).isEqualTo("running");
        jdbc.update("UPDATE analytics_step SET lease_until = CURRENT_TIMESTAMP WHERE job_id = ?", baseline);
        assertThat(jobs.claim(WorkerPool.general)).isEmpty();
        Lease retry = jobs.claim(WorkerPool.baseline).orElseThrow();
        assertThat(retry.jobId()).isEqualTo(baseline);
        assertThat(retry.attempts()).isEqualTo(2);
        assertThat(jobs.complete(first, null)).isFalse();
        assertThat(jobs.complete(retry, null)).isTrue();
        assertThat(jobs.replayArtifact(baseline).orElseThrow().artifact().token()).isEqualTo(retry.token());
    }

    @Test
    void aReplacementWorkerResumesExpiredWorkAndRejectsTheOldLease() {
        UUID id = jobs.submitStops(null, BATCH, "crash", STEPS).id();
        Lease original = jobs.claim().orElseThrow();
        assertThat(jobs.status(id).orElseThrow().status()).isEqualTo("running");
        jdbc.update("""
                UPDATE analytics_step SET lease_until = CURRENT_TIMESTAMP - INTERVAL '1 second'
                WHERE job_id = ? AND position = 0
                """, id);

        AnalyticsRepository replacement = workerRepository();
        Lease restarted = replacement.claim().orElseThrow();
        assertThat(restarted.jobId()).isEqualTo(id);
        assertThat(restarted.attempts()).isEqualTo(2);
        assertThat(restarted.token()).isNotEqualTo(original.token());
        assertThat(replacement.renew(original)).isFalse();
        assertThat(replacement.complete(original, null)).isFalse();
        jdbc.update("""
                UPDATE analytics_step SET available_at = CURRENT_TIMESTAMP - INTERVAL '30 seconds'
                WHERE job_id = ? AND position = 1
                """, id);
        assertThat(replacement.complete(restarted, null)).isTrue();

        Lease publication = replacement.claim().orElseThrow();
        assertThat(publication.queueWait()).isLessThan(Duration.ofSeconds(5));
        Artifact artifact = replacement.prerequisiteArtifact(publication);
        assertThat(artifact.token()).isEqualTo(restarted.token());
        assertThat(replacement.complete(publication, new Publication(RESULT, artifact))).isTrue();
        assertThat(replacement.status(id).orElseThrow().status()).isEqualTo("completed");
        assertThat(replacement.result(BATCH, RESULT)).contains(artifact);
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM analytics_result", Integer.class)).isEqualTo(1);
    }

    @Test
    void olderCompletionCannotOverwriteANewerVersion() {
        UUID oldId = jobs.submitStops(null, BATCH, "older", STEPS).id();
        Lease oldWork = jobs.claim().orElseThrow();
        UUID newId = jobs.submitStops(null, BATCH, "newer", STEPS).id();
        Lease newWork = jobs.claim().orElseThrow();
        assertThat(newWork.jobId()).isEqualTo(newId);
        assertThat(jobs.complete(newWork, null)).isTrue();
        Artifact newArtifact = publishNext(newId);

        assertThat(jobs.complete(oldWork, null)).isTrue();
        Artifact oldArtifact = publishNext(oldId);
        assertThat(jobs.result(BATCH, RESULT)).contains(newArtifact);
        assertThat(jobs.latestSchedule(BATCH)).contains(newArtifact);
        assertThat(jobs.publishedVersion(oldId, 0, DATE)).contains(oldArtifact);
        assertThat(jobs.publishedVersion(newId, 0, DATE.plusDays(1))).isEmpty();
    }

    @Test
    void terminalFailureAfterThreeAttemptsSkipsPublication() {
        UUID id = jobs.submitStops(null, BATCH, "retry", STEPS).id();
        for (int attempt = 1; attempt <= 3; attempt++) {
            Lease lease = jobs.claim().orElseThrow();
            assertThat(lease.attempts()).isEqualTo(attempt);
            assertThat(jobs.fail(lease, "stage_io_error", true)).isTrue();
        }
        Status status = jobs.status(id).orElseThrow();
        assertThat(status.status()).isEqualTo("failed");
        assertThat(status.steps()).extracting(StepStatus::status).containsExactly("failed", "skipped");
        assertThat(status.steps().get(0).errorCode()).isEqualTo("stage_io_error");
        assertThat(jobs.result(BATCH, RESULT)).isEmpty();
        assertThat(jobs.claim()).isEmpty();
    }

    @Test
    void batchActivationRollsBackWhenJobInsertFails() {
        UUID previous = jobs.submitStops(null, BATCH, "used-key", STEPS).id();
        UUID secondBatch = UUID.randomUUID();
        assertThatThrownBy(() -> jobs.activateBatch(null, secondBatch, "used-key", STEPS))
                .isInstanceOf(DataIntegrityViolationException.class);
        assertThat(jobs.activeBatch()).isNull();
        assertThat(jobs.status(previous)).isPresent();
    }

    @Test
    void concurrentReplaysKeepCandidatePairsTogetherAndRespectQueueCapacity() throws Exception {
        var limited = workerRepository(5);
        var clients = Executors.newFixedThreadPool(8);
        var start = new CountDownLatch(1);
        try {
            var futures = IntStream.range(0, 20).mapToObj(client -> clients.submit(() -> {
                start.await();
                try {
                    limited.submitReplay(UUID.randomUUID(), BATCH, DATE.atTime(8, 0), DATE.atTime(11, 0), "model", "rules");
                    return true;
                } catch (QueueFull expected) {
                    return false;
                }
            })).toList();
            start.countDown();
            int accepted = 0;
            for (var future : futures) {
                if (future.get(10, TimeUnit.SECONDS)) {
                    accepted++;
                }
            }
            assertThat(accepted).isEqualTo(2);
            assertThat(limited.queueLoad()).isEqualTo(new QueueLoad(4, 5));
            assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM analytics_job", Integer.class)).isEqualTo(4);
        } finally {
            clients.shutdownNow();
        }
    }

    @Test
    void fullQueueReusesExistingJobAndReleasesCapacityAfterTerminalFailure() {
        var limited = workerRepository(2);
        Submission accepted = limited.submitStops(null, BATCH, "original", STEPS);
        assertThat(limited.queueLoad().pendingSteps()).isEqualTo(2);
        assertThat(limited.submitStops(null, BATCH, "original", STEPS)).isEqualTo(new Submission(accepted.id(), true));
        UUID replacementBatch = UUID.randomUUID();
        assertThatThrownBy(() -> limited.activateBatch(null, replacementBatch, "replacement", STEPS))
                .isInstanceOfSatisfying(QueueFull.class, failure -> assertThat(failure.oversized()).isFalse());
        assertThat(limited.activeBatch()).isNull();

        Lease running = limited.claim().orElseThrow();
        assertThat(limited.queueLoad().pendingSteps()).isEqualTo(2);
        assertThat(limited.fail(running, "test_failure", false)).isTrue();
        assertThat(limited.status(accepted.id()).orElseThrow().steps())
                .extracting(StepStatus::status).containsExactly("failed", "skipped");
        assertThat(limited.queueLoad().pendingSteps()).isZero();
        assertThatThrownBy(() -> workerRepository(1).submitStops(null, BATCH, "oversized", STEPS))
                .isInstanceOfSatisfying(QueueFull.class, failure -> assertThat(failure.oversized()).isTrue());
        assertThat(limited.submitStops(null, BATCH, "fresh", STEPS).reused()).isFalse();
    }

    @Test
    void differentReplicaOnlyReceivesCommittedWorkAndRetryTimers() throws Exception {
        var db = new org.springframework.boot.autoconfigure.jdbc.DataSourceProperties();
        db.setUrl(postgres.getJdbcUrl());
        db.setUsername(postgres.getUsername());
        db.setPassword(postgres.getPassword());
        var other = new AnalyticsSignals(jdbc, db);
        var events = new java.util.concurrent.LinkedBlockingQueue<String>();
        other.start((pool, delay) -> events.add(pool + ":" + delay));
        try {
            // Initial catch-up is emitted only after LISTEN is active.
            assertThat(events.poll(5, TimeUnit.SECONDS)).isEqualTo("general:0");
            assertThat(events.poll(5, TimeUnit.SECONDS)).isEqualTo("baseline:0");
            var transactions = new TransactionTemplate(transactionManager);
            transactions.executeWithoutResult(tx -> {
                jobs.submitStops(null, BATCH, "rolled-back", STEPS);
                tx.setRollbackOnly();
            });
            transactions.executeWithoutResult(tx -> {
                jobs.submitStops(null, BATCH, "committed", STEPS);
                assertThat(events).isEmpty();
            });
            assertThat(events.poll(5, TimeUnit.SECONDS)).isEqualTo("general:0");
            var retry = jobs.claim().orElseThrow();
            assertThat(jobs.fail(retry, "test", true)).isTrue();
            assertThat(events.poll(5, TimeUnit.SECONDS)).isEqualTo("general:0");
            assertThat(jobs.complete(jobs.claim().orElseThrow(), null)).isTrue();
            assertThat(events.poll(5, TimeUnit.SECONDS)).isEqualTo("general:0");
            assertThat(jobs.duePools()).containsExactly(WorkerPool.general);
        } finally {
            other.stop();
        }
    }

    private Artifact publishNext(UUID expectedJob) {
        Lease publication = jobs.claim().orElseThrow();
        assertThat(publication.jobId()).isEqualTo(expectedJob);
        Artifact artifact = jobs.prerequisiteArtifact(publication);
        assertThat(jobs.complete(publication, new Publication(RESULT, artifact))).isTrue();
        return artifact;
    }

    private AnalyticsRepository workerRepository() {
        return workerRepository(128);
    }

    private AnalyticsRepository workerRepository(int capacity) {
        var options = new AnalyticsOptions(0, 0, Duration.ofMillis(50), Duration.ofSeconds(30),
                Duration.ZERO, 3, "test-model", capacity);
        var db = new org.springframework.boot.autoconfigure.jdbc.DataSourceProperties();
        db.setUrl(postgres.getJdbcUrl());
        return new AnalyticsRepository(jdbc, transactionManager, options, new AnalyticsSignals(jdbc, db));
    }
}
