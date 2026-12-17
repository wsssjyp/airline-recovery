package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.List;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.DeserializationFeature;

import static org.assertj.core.api.Assertions.assertThat;

class PythonAnalyticsReplayTest {
    @Test
    @EnabledIfEnvironmentVariable(named = "AIRLINE_TEST_SNAPSHOT", matches = ".+")
    void sameInputReusesProcessWithIndependentOutputs(@TempDir Path work) throws Exception {
        var paths = new AnalyticsPaths("", work.toString(), System.getenv().getOrDefault("AIRLINE_PYTHON", "python"),
                Duration.ofMinutes(3));
        var worker = new PythonAnalytics(paths);
        var snapshot = Path.of(System.getenv("AIRLINE_TEST_SNAPSHOT"));
        var json = new ObjectMapper().findAndRegisterModules();
        var input = json.readValue(snapshot.resolve("departures.json").toFile(), RecoveryEvaluation.Input.class);
        var airport = System.getenv().getOrDefault("AIRLINE_TEST_AIRPORT", "ZGGG");
        int spacing = "ZGSZ".equals(airport) ? 2 : 1;
        try {
            long predictor = -1;
            if (input.dynamicCapacity() != null) {
                long startup = System.nanoTime();
                worker.warmup();
                System.out.println("Worker warmup ms=" + (System.nanoTime() - startup) / 1_000_000);
                Path dashboard = work.resolve("dashboard");
                worker.run(dashboard, "forecast", paths.prepared(AnalyticsPaths.BASELINE).toString(), dashboard.toString());
                var session = json.readTree(dashboard.resolve("forecast-timing.json").toFile());
                assertThat(session.required("sequence").asInt()).isEqualTo(2);
                predictor = session.required("pid").asLong();
                assertThat(dashboard.resolve("STGMAGNet/all.json")).isNotEmptyFile();
            }
            for (int attempt = 0; attempt < 3; attempt++) {
                var output = work.resolve("run-" + attempt);
                Files.createDirectories(output);
                Files.writeString(output.resolve("dispatch.json"), "{\"spacing\":" + spacing + "}");
                long start = System.nanoTime();
                worker.run(output, "replay", snapshot.toString(), output.toString(),
                        "2025-05-24 08:00:00", "2025-05-24 11:00:00", airport);
                var metrics = json.readTree(output.resolve("DQN/timings.json").toFile());
                System.out.println("Replay ms=" + (System.nanoTime() - start) / 1_000_000 + " " + metrics);
                assertThat(metrics.get("model_hit").asBoolean()).isEqualTo(attempt > 0);
                assertThat(metrics.get("graph_hit").asBoolean()).isEqualTo(attempt > 0);
                assertThat(json.readTree(output.resolve(AnalyticsPaths.SCHEDULE).toFile()).size()).isPositive();
                if (input.dynamicCapacity() != null) {
                    if (attempt == 0) {
                        assertThat(metrics.required("predictor").required("pid").asLong()).isEqualTo(predictor);
                        assertThat(metrics.required("predictor").required("sequence").asInt()).isEqualTo(3);
                    }
                    assertThat(metrics.path("forecast_hit").asBoolean()).isEqualTo(attempt > 0);
                    var startTime = LocalDateTime.parse("2025-05-24T08:00");
                    var endTime = startTime.plusHours(3);
                    var fifo = input.rotations() != null
                            ? RecoveryEvaluation.rotationFifo(input, startTime, endTime, spacing, null)
                            : RecoveryEvaluation.fifo(RecoveryEvaluation.affected(input, startTime, endTime),
                            endTime, spacing, input.dynamicCapacity());
                    assertThat(RecoveryEvaluation.evaluate(input, startTime, endTime, fifo, 0, spacing).valid()).isTrue();
                }
                if ("fair-dqn-v4".equals(metrics.path("policy").asText())) {
                    assertThat(metrics.required("max_bypasses").asInt()).isBetween(0, 3);
                }
                if (metrics.has("policy")) {
                    List<RecoveryEvaluation.ScheduleEntry> schedule = json
                            .readerFor(new TypeReference<List<RecoveryEvaluation.ScheduleEntry>>() {})
                            .without(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                            .readValue(output.resolve(AnalyticsPaths.SCHEDULE).toFile());
                    var result = RecoveryEvaluation.evaluate(input, LocalDateTime.parse("2025-05-24T08:00"),
                            LocalDateTime.parse("2025-05-24T11:00"), schedule, 0, spacing);
                    assertThat(result.issues()).isEmpty();
                    if (input.rotations() != null) assertThat(result.metrics().networkDelayMinutes()).isPositive();
                    assertThat(result.metrics().unresolved()).isZero();
                    assertThat(metrics.get("decisions").asInt()).isGreaterThanOrEqualTo(schedule.size());
                }
                assertThat(Files.mismatch(work.resolve("run-0").resolve(AnalyticsPaths.SCHEDULE),
                        output.resolve(AnalyticsPaths.SCHEDULE))).isEqualTo(-1);
            }
        } finally {
            worker.close();
        }
    }
}
