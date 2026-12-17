package com.airline.platform.analytics;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.EnumMap;
import java.util.concurrent.atomic.AtomicInteger;
import io.micrometer.core.instrument.Tags;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

import static com.airline.platform.analytics.AnalyticsJob.*;
import static com.airline.platform.analytics.AnalyticsPaths.*;

@Component
final class AnalyticsWorker {

    private static final DateTimeFormatter MODEL_TIME = DateTimeFormatter.ofPattern("uuuu-MM-dd HH:mm:ss");
    private static final Logger log = LoggerFactory.getLogger(AnalyticsWorker.class);

    private final AnalyticsRepository jobs;
    private final AnalyticsPaths paths;
    private final PythonAnalytics python;
    private final AnalyticsOptions options;
    private final ArtifactStorage storage;
    private final RecoveryCases recovery;
    private final MeterRegistry metrics;
    private final AnalyticsSignals signals;
    private final EnumMap<WorkerPool, AtomicInteger> active = new EnumMap<>(WorkerPool.class);
    private final ExecutorService generalWorkers;
    private final ExecutorService baselineWorkers;
    private final Gate general = new Gate();
    private final Gate baseline = new Gate();
    private final ScheduledExecutorService timers = Executors.newSingleThreadScheduledExecutor();
    private final ScheduledExecutorService heartbeats = Executors.newSingleThreadScheduledExecutor();

    AnalyticsWorker(AnalyticsRepository jobs, AnalyticsPaths paths, PythonAnalytics python,
                    AnalyticsOptions options, MeterRegistry metrics, RecoveryCases recovery, ArtifactStorage storage,
                    AnalyticsSignals signals) {
        this.signals = signals;
        this.jobs = jobs;
        this.paths = paths;
        this.python = python;
        this.options = options;
        this.metrics = metrics;
        metrics.gauge("airline.analytics.queue.pending", jobs, j -> j.queueLoad().pendingSteps());
        metrics.gauge("airline.analytics.queue.capacity", options, AnalyticsOptions::maxPendingSteps);
        for (var pool : WorkerPool.values()) {
            active.put(pool, metrics.gauge("airline.analytics.active", Tags.of("pool", pool.name()), new AtomicInteger()));
        }
        this.storage = storage;
        this.recovery = recovery;
        this.generalWorkers = Executors.newFixedThreadPool(Math.max(options.workers(), 1));
        this.baselineWorkers = Executors.newFixedThreadPool(Math.max(options.baselineWorkers(), 1));
    }

    @EventListener(ApplicationReadyEvent.class)
    void start() {
        if (options.workers() == 0) {
            return;
        }
        signals.start(this::wake);
        long period = options.reconciliationInterval().toMillis();
        timers.scheduleWithFixedDelay(this::reconcile, period, period, TimeUnit.MILLISECONDS);
        for (int i = 0; i < options.baselineWorkers(); i++) {
            baselineWorkers.execute(() -> consume(baseline, WorkerPool.baseline));
        }
        for (int i = 0; i < options.workers(); i++) {
            generalWorkers.execute(() -> {
                Timer.Sample startup = Timer.start(metrics);
                try {
                    python.warmup();
                    startup.stop(metrics.timer("airline.analytics.warmup", "outcome", "ready"));
                } catch (IOException failure) {
                    startup.stop(metrics.timer("airline.analytics.warmup", "outcome", "failed"));
                    log.warn("STGMAGNet warmup failed; next model request will restart the process", failure);
                }
                consume(general, options.baselineWorkers() == 0 ? null : WorkerPool.general);
            });
        }
    }

    private void wake(WorkerPool pool, long delayMillis) {
        Gate gate = pool == WorkerPool.baseline && options.baselineWorkers() > 0 ? baseline : general;
        if (delayMillis == 0) {
            gate.signal();
        } else {
            try {
                timers.schedule(gate::signal, delayMillis, TimeUnit.MILLISECONDS);
            } catch (RejectedExecutionException stopping) {
                // A committed retry remains durable for another replica or startup.
                log.debug("Retry timer stopped");
            }
        }
    }

    private void reconcile() {
        try {
            if (storage.mounted()) {
                for (WorkerPool pool : jobs.duePools()) wake(pool, 0);
            }
        } catch (RuntimeException failure) {
            log.warn("Could not reconcile missed analytics work", failure);
        }
    }

    private void consume(Gate gate, WorkerPool pool) {
        long seen = -1; // Initial drain also picks up tasks committed while offline.
        var claims = metrics.counter("airline.analytics.claims", "pool", pool == null ? "shared" : pool.name());
        while (!Thread.currentThread().isInterrupted()) {
            try {
                seen = gate.awaitChange(seen);
                while (!Thread.currentThread().isInterrupted() && storage.mounted()) {
                    claims.increment();
                    var lease = pool == null ? jobs.claim() : jobs.claim(pool);
                    if (lease.isEmpty()) break;
                    execute(lease.get());
                }
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
            } catch (RuntimeException failure) {
                log.error("Analytics consumer failed; outstanding leases will be reconciled", failure);
            }
        }
    }

    // A signal between the empty SELECT and wait must not be lost. A burst costs
    // one generation change per signal, without enqueuing work items in memory.
    static final class Gate {
        private long generation;

        synchronized void signal() {
            generation++;
            notifyAll();
        }

        synchronized long awaitChange(long previous) throws InterruptedException {
            while (generation == previous) wait();
            return generation;
        }
    }

    private void execute(Lease lease) {
        String stage = lease.step().operation().name();
        String pool = lease.pool().name();
        metrics.timer("airline.analytics.queue.wait", "stage", stage, "pool", pool).record(lease.queueWait());
        if (lease.attempts() > 1) {
            metrics.counter("airline.analytics.stage.retries", "stage", stage, "pool", pool).increment();
        }
        long interval = options.lease().toMillis() / 3;
        var heartbeat = heartbeats.scheduleWithFixedDelay(() -> renew(lease), interval, interval, TimeUnit.MILLISECONDS);
        Timer.Sample sample = Timer.start(metrics);
        String outcome = "lease_lost";
        active.get(lease.pool()).incrementAndGet();
        RecoveryEvaluation.Evaluation plan = null;
        try {
            Publication publication = switch (lease.step().operation()) {
                case forecast, recover -> {
                    plan = runModel(lease);
                    yield null;
                }
                case publish_forecast, publish_recovery -> preparePublication(lease);
            };
            if (storage.mounted() && jobs.complete(lease, publication)) {
                outcome = "completed";
                if (plan != null) recordPlan(lease.strategy(), plan);
                if (publication == null && (lease.strategy() == null || lease.strategy() == RecoveryStrategy.dqn)) {
                    recordInference(lease);
                }
            }
        } catch (ModelVersionChanged failure) {
            if (jobs.fail(lease, "model_version_changed", false)) {
                outcome = "failed";
            }
        } catch (IOException failure) {
            if (!Thread.currentThread().isInterrupted() && storage.mounted()) {
                log.warn("Analytics job {} stage {} attempt {} failed", lease.jobId(), stage, lease.attempts(), failure);
                if (jobs.fail(lease, "stage_io_error", true)) {
                    outcome = "failed";
                }
            }
        } finally {
            active.get(lease.pool()).decrementAndGet();
            heartbeat.cancel(false);
            if (lease.strategy() != null) {
                sample.stop(metrics.timer("airline.recovery.strategy.duration",
                        "strategy", lease.strategy().name(), "outcome", outcome));
            }
            sample.stop(metrics.timer("airline.analytics.stage.duration", "stage", stage, "pool", pool, "outcome", outcome));
        }
    }

    private void recordPlan(RecoveryStrategy method, RecoveryEvaluation.Evaluation plan) {
        var tags = Tags.of("strategy", method.name());
        metrics.counter("airline.recovery.plans", tags.and("valid", Boolean.toString(plan.valid()))).increment();
        if (!plan.valid()) return;
        var m = plan.metrics();
        if (m.networkDelayMinutes() != null) {
            metrics.summary("airline.recovery.network.delay.minutes", tags).record(m.networkDelayMinutes().doubleValue());
        }
        if (m.p95DelayMinutes() != null) {
            metrics.summary("airline.recovery.p95.delay.minutes", tags).record(m.p95DelayMinutes().doubleValue());
        }
    }

    private void recordInference(Lease lease) {
        boolean forecast = lease.step().operation() == Operation.forecast;
        var file = paths.attempt(new Artifact(lease.jobId(), lease.position(), lease.token()))
                .resolve(forecast ? "forecast-timing.json" : "DQN/timings.json");
        if (!Files.isRegularFile(file)) return;
        try {
            var data = new com.fasterxml.jackson.databind.ObjectMapper().readTree(file.toFile());
            double ms = data.path(forecast ? "elapsed_ms" : "forecast_ms").asDouble(-1);
            if (ms >= 0 && Double.isFinite(ms)) {
                metrics.timer("airline.forecast.duration", "source", forecast ? "dashboard" : "dispatch",
                        "cache", data.path("forecast_hit").asBoolean() ? "hit" : "miss")
                        .record(Math.round(ms * 1_000_000), TimeUnit.NANOSECONDS);
            }
        } catch (IOException e) {
            log.warn("Unable to read timing data for completed step", e);
        }
    }

    private RecoveryEvaluation.Evaluation runModel(Lease lease) throws IOException {
        if (lease.step().operation() == Operation.recover) {
            var replay = recovery.byJob(lease.jobId());
            if (replay.isPresent()) {
                if (lease.jobId().equals(replay.get().dqnJob()) && !options.supportsReplay(lease.modelVersion())) {
                    throw new ModelVersionChanged();
                }
                return recovery.generate(replay.get(), lease);
            }
        }
        if (!lease.modelVersion().equals(options.modelVersion())) {
            throw new ModelVersionChanged();
        }
        Path input = paths.prepared(lease.batchId());
        Path output = paths.attempt(new Artifact(lease.jobId(), lease.position(), lease.token()));
        Step step = lease.step();
        if (step.operation() == Operation.forecast) {
            python.run(output, "forecast", input.toString(), output.toString());
            checkFiles(output, FORECAST_FILES);
        } else {
            python.run(output, "recover", input.toString(), output.toString(),
                    step.start().format(MODEL_TIME), step.end().format(MODEL_TIME));
            checkFiles(output, recoveryFiles(step.date()));
        }
        return null;
    }

    private Publication preparePublication(Lease lease) throws IOException {
        Artifact artifact = jobs.prerequisiteArtifact(lease);
        boolean forecast = lease.step().operation() == Operation.publish_forecast;
        LocalDate date = lease.step().date();
        checkFiles(paths.attempt(artifact), forecast ? FORECAST_FILES : recoveryFiles(date));
        return new Publication(forecast ? FORECAST_KEY : recoveryKey(date), artifact);
    }

    private void checkFiles(Path output, List<String> names) throws IOException {
        for (String name : names) {
            Path file = output.resolve(name);
            if (!Files.isRegularFile(file) || Files.size(file) == 0) {
                throw new IOException("Missing model artifact: " + name);
            }
        }
    }

    private void renew(Lease lease) {
        try {
            jobs.renew(lease);
        } catch (RuntimeException failure) {
            log.warn("Could not renew analytics lease for job {} step {}", lease.jobId(), lease.position(), failure);
        }
    }

    @PreDestroy
    void stop() {
        signals.stop();
        timers.shutdownNow();
        generalWorkers.shutdownNow();
        baselineWorkers.shutdownNow();
        heartbeats.shutdownNow();
        try {
            generalWorkers.awaitTermination(5, TimeUnit.SECONDS);
            baselineWorkers.awaitTermination(5, TimeUnit.SECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
    }

    private static class ModelVersionChanged extends IOException {}
}
