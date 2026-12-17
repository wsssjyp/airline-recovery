package com.airline.platform.analytics;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

@Component
final class AnalyticsPaths {

    static final UUID BASELINE = new UUID(0, 0);
    static final String FORECAST_KEY = "forecast";
    static final String SCHEDULE = "DQN/schedule.json";
    static final List<String> FORECAST_FILES = List.of("STGMAGNet/all.json", "STGMAGNet/backlog.json");

    private final Path root;
    private final Path workspace;
    private final String python;
    private final Duration timeout;

    AnalyticsPaths(@Value("${AIRLINE_PROJECT_ROOT:}") String projectRoot,
                   @Value("${AIRLINE_DATA_ROOT:}") String dataRoot,
                   @Value("${AIRLINE_PYTHON:python}") String python,
                   @Value("${AIRLINE_PROCESS_TIMEOUT:PT15M}") Duration timeout) {
        Path current = Path.of("").toAbsolutePath();
        this.root = !projectRoot.isBlank() ? Path.of(projectRoot).toAbsolutePath().normalize()
                : Files.isDirectory(current.resolve("src/server")) ? current : current.resolve("..").normalize();
        this.workspace = dataRoot.isBlank() ? root.resolve("springboot-enterprise/data/analytics")
                : Path.of(dataRoot).toAbsolutePath().normalize();
        this.python = python;
        this.timeout = timeout;
    }

    Path root() {
        return root;
    }

    Path workspace() {
        return workspace;
    }

    String python() {
        return python;
    }

    Duration timeout() {
        return timeout;
    }

    Path batch(UUID id) {
        return workspace.resolve("batches").resolve(id.toString());
    }

    Path prepared(UUID id) {
        return BASELINE.equals(id) ? root.resolve("public") : batch(id).resolve("output");
    }

    Path attempt(AnalyticsJob.Artifact artifact) {
        return workspace.resolve("jobs").resolve(artifact.jobId().toString())
                .resolve("steps").resolve(Integer.toString(artifact.position())).resolve(artifact.token().toString());
    }

    Path replay(UUID id) {
        return workspace.resolve("recovery-cases").resolve(id.toString());
    }

    static String recoveryKey(LocalDate date) {
        return "recovery:" + date;
    }

    static String backlog(LocalDate date) {
        return "backlog/" + date + "_merged_df.json";
    }

    static String chart(LocalDate date) {
        return "evaluation/" + date + ".png";
    }

    static List<String> recoveryFiles(LocalDate date) {
        return List.of(SCHEDULE, backlog(date), chart(date));
    }
}
