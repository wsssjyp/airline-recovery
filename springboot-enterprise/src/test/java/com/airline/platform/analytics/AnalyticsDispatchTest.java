package com.airline.platform.analytics;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.autoconfigure.jdbc.DataSourceProperties;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static com.airline.platform.analytics.AnalyticsJob.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.Mockito.*;

class AnalyticsDispatchTest {
    private final UUID batch = UUID.randomUUID();
    private final List<Step> steps = List.of(new Step(Operation.forecast, null, null, null, null),
            new Step(Operation.publish_forecast, null, null, null, 0));
    private final AnalyticsOptions options = new AnalyticsOptions(1, 1, Duration.ofHours(1),
            Duration.ofSeconds(10), Duration.ofMillis(120), 3, "test", 128);
    private AnalyticsRepository jobs;
    private AnalyticsSignals signals;
    private JdbcTemplate jdbc;
    private TransactionTemplate tx;

    @BeforeEach
    void setup() {
        var db = new DataSourceProperties();
        db.setUrl("jdbc:h2:mem:" + UUID.randomUUID() + ";MODE=PostgreSQL;DB_CLOSE_DELAY=-1");
        var source = new DriverManagerDataSource(db.getUrl(), "sa", "");
        Flyway.configure().dataSource(source).load().migrate();
        jdbc = new JdbcTemplate(source);
        var manager = new JdbcTransactionManager(source);
        tx = new TransactionTemplate(manager);
        signals = new AnalyticsSignals(jdbc, db);
        jobs = new AnalyticsRepository(jdbc, manager, options, signals);
    }

    @Test
    void notifyAfterOuterCommitOnlyAndRouteBothPools() {
        var events = new ArrayList<String>();
        signals.start((pool,delay) -> events.add(pool + ":" + delay));
        tx.executeWithoutResult(status -> {
            jobs.submitStops(null, batch, "discard", steps);
            status.setRollbackOnly();
        });
        assertThat(jobs.duePools()).isEmpty();
        tx.executeWithoutResult(status -> {
            var start = java.time.LocalDateTime.parse("2025-05-24T08:00");
            jobs.submitReplay(UUID.randomUUID(), batch, start, start.plusHours(1), "test", "fifo");
            assertThat(events).isEmpty();
        });
        assertThat(events).containsExactly("general:0","baseline:0");
        assertThat(jobs.duePools()).containsExactlyInAnyOrder(WorkerPool.general,WorkerPool.baseline);
        signals.stop();
    }

    @Test
    void emptyWorkersParkAndRetryPublishesWithoutPeriodicScan(@TempDir Path root) throws Exception {
        var paths = new AnalyticsPaths("", root.toString(), "python", Duration.ofSeconds(30));
        var python = mock(PythonAnalytics.class);
        var metrics = new SimpleMeterRegistry();
        var calls = new AtomicInteger();
        doAnswer(invocation -> {
            if (calls.incrementAndGet() == 1) throw new IOException("simulated transient failure");
            Path output = invocation.getArgument(0);
            for (String file : AnalyticsPaths.FORECAST_FILES) {
                Files.createDirectories(output.resolve(file).getParent());
                Files.writeString(output.resolve(file), "{}");
            }
            return null;
        }).when(python).run(any(Path.class), eq("forecast"), anyString(), anyString());
        var worker = new AnalyticsWorker(jobs, paths, python, options, metrics, mock(RecoveryCases.class),
                new ArtifactStorage(paths, "", false, ""), signals);
        worker.start();
        try {
            var claims = metrics.counter("airline.analytics.claims", "pool", "general");
            await().atMost(Duration.ofSeconds(4)).until(() -> claims.count() == 1);
            await().during(Duration.ofMillis(1100)).atMost(Duration.ofSeconds(3)).until(() -> claims.count() == 1);
            var submitted = jobs.submitStops(null, batch, "forecast", steps);
            await().atMost(Duration.ofSeconds(5)).until(() ->
                    jobs.status(submitted.id()).orElseThrow().status().equals("completed"));
            assertThat(calls.get()).isEqualTo(2);
            assertThat(jobs.status(submitted.id()).orElseThrow().steps()).extracting(StepStatus::attempts)
                    .containsExactly(2,1);
            assertThat(jobs.duePools()).isEmpty();
            assertThat(metrics.counter("airline.analytics.claims","pool","baseline").count()).isEqualTo(1);
            verify(python).warmup();
        } finally {
            worker.stop();
            metrics.close();
        }
    }

    @Test
    void reconciliationFindsAbandonedLeaseButIgnoresRunningAndBlockedSteps() {
        jobs.submitStops(null, batch, "abandoned", steps);
        Lease first = jobs.claim().orElseThrow();
        assertThat(jobs.duePools()).isEmpty();
        jdbc.update("UPDATE analytics_step SET lease_until = DATEADD('SECOND', -1, CURRENT_TIMESTAMP) WHERE status='running'");
        assertThat(jobs.duePools()).containsExactly(WorkerPool.general);
        Lease replacement = jobs.claim().orElseThrow();
        assertThat(jobs.complete(first, null)).isFalse();
        assertThat(jobs.complete(replacement, null)).isTrue();
        assertThat(jobs.duePools()).containsExactly(WorkerPool.general);
    }
}
