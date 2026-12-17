package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

import static com.airline.platform.analytics.RecoveryEvaluation.*;
import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class RecoveryCasesTest {
    private static final LocalDateTime START = LocalDateTime.parse("2025-05-24T08:00:00");
    private static final LocalDateTime END = START.plusHours(3);
    private static final LocalDateTime PLANNED = START.plusMinutes(15);

    @TempDir
    Path directory;

    @Test
    void closureCoverageAndReviewAreBoundToTheActualTaskVersion() throws Exception {
        var source = new DriverManagerDataSource("jdbc:h2:mem:" + UUID.randomUUID()
                + ";MODE=PostgreSQL;DB_CLOSE_DELAY=-1", "sa", "");
        Flyway.configure().dataSource(source).load().migrate();
        var jdbc = new JdbcTemplate(source);
        var manager = new JdbcTransactionManager(source);
        var options = new AnalyticsOptions(0, 0, Duration.ofMillis(500), Duration.ofMinutes(1),
                Duration.ZERO, 1, "test-dqn", 128);
        var jobs = new AnalyticsRepository(jdbc, manager, options, mock(AnalyticsSignals.class));
        var paths = new AnalyticsPaths(directory.toString(), directory.resolve("state").toString(), "python", Duration.ofMinutes(1));
        var objectMapper = new ObjectMapper().findAndRegisterModules().disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);
        var python = mock(PythonAnalytics.class);
        var analytics = mock(AnalyticsService.class);
        when(analytics.activeBatch()).thenReturn(new AnalyticsService.ActiveBatch(null, AnalyticsPaths.BASELINE));
        when(analytics.dates(paths.prepared(AnalyticsPaths.BASELINE))).thenReturn(List.of(START.toLocalDate()));
        Path module = directory.resolve("src/server/DQNGNNFlightRecovery");
        for (Path file : List.of(directory.resolve("public/weather.csv"), module.resolve("Data/raw/airports.csv"),
                module.resolve("results/models/fair_dqn_v4.zip"))) {
            Files.createDirectories(file.getParent());
            Files.writeString(file, "fixture");
        }
        Input input = new Input(List.of(new Flight("one", "CZ101", "ZBAA", PLANNED),
                new Flight("two", "CZ102", "ZSPD", PLANNED), new Flight("three", "CZ103", "ZUUU", END)), 0, 0);
        doAnswer(invocation -> {
            Path snapshot = invocation.getArgument(0);
            Files.writeString(snapshot.resolve("flight_full.csv"), "fixture flights");
            objectMapper.writeValue(snapshot.resolve("departures.json").toFile(), input);
            return null;
        }).when(python).run(any(Path.class), eq("snapshot"), anyString(), anyString(), anyString(), eq("ZGGG"), anyString(), anyString());
        doAnswer(invocation -> {
            Path output = invocation.getArgument(0);
            Path schedule = output.resolve(AnalyticsPaths.SCHEDULE);
            Files.createDirectories(schedule.getParent());
            objectMapper.writeValue(schedule.toFile(), List.of(
                    new ScheduleEntry("one", PLANNED.toString(), START.plusHours(1).toString()),
                    new ScheduleEntry("FAKE-9999", PLANNED.toString(), END.toString())));
            return null;
        }).when(python).run(any(Path.class), eq("replay"), anyString(), anyString(), anyString(), anyString(), eq("ZGGG"));

        var cases = new RecoveryCases(jdbc, manager, analytics, jobs, paths, options, objectMapper, python,
                org.mockito.Mockito.mock(RecoveryFlightClient.class), new RecoveryAirports("ZGGG",
                        List.of(new RecoveryAirports.Airport("ZGGG", "广州白云机场", "Asia/Shanghai"))));
        var replay = cases.create(START, END, null, null, null);
        assertThat(replay.airport()).isEqualTo("ZGGG");
        assertThat(replay.minimumDepartureSpacingMinutes()).isNull();
        var explanation = new RecoveryExplanation(cases);
        assertThat(explanation.explain(replay.id(), null).status()).isEqualTo("partial");
        for (int i = 0; i < 2; i++) {
            var lease = jobs.claim().orElseThrow();
            assertThat(lease.batchId()).isEqualTo(replay.batchId());
            cases.generate(cases.byJob(lease.jobId()).orElseThrow(), lease);
            assertThat(jobs.complete(lease, null)).isTrue();
        }
        assertThat(jobs.result(replay.batchId(), AnalyticsPaths.recoveryKey(START.toLocalDate()))).isEmpty();

        var view = cases.view(replay.id());
        var dqn = view.candidates().get(0);
        var fifo = view.candidates().get(1);
        var invalid = cases.evaluation(replay.id(), dqn.jobId(), dqn.artifactVersion());
        assertThat(invalid.valid()).isFalse();
        assertThat(invalid.issues()).anySatisfy(issue -> {
            assertThat(issue.code()).isEqualTo("departure_in_closure");
            assertThat(issue.flightId()).isEqualTo("one");
            assertThat(issue.flightNumber()).isEqualTo("CZ101");
        });
        assertThat(invalid.flights()).extracting(PlanRow::flightId).containsExactly("one", "two");
        assertThat(invalid.flights().get(1).proposed()).isNull();
        assertThat(invalid.metrics().adjusted()).isEqualTo(1);
        assertThat(invalid.metrics().unmatchedScheduleRows()).isEqualTo(1);
        assertThat(invalid.metrics().unresolved()).isEqualTo(1);
        assertThat(invalid.metrics().totalShiftMinutes()).isEqualByComparingTo("45");
        assertThat(invalid.backlog().get(invalid.backlog().size() - 1).pending()).isEqualTo(1);

        var baseline = cases.evaluation(replay.id(), fifo.jobId(), fifo.artifactVersion());
        assertThat(baseline.valid()).isTrue();
        assertThat(baseline.flights()).extracting(PlanRow::proposed).containsExactly(END, END.plusMinutes(1));
        assertThat(baseline.metrics().totalShiftMinutes()).isEqualByComparingTo("331");
        assertThatThrownBy(() -> cases.review(replay.id(), dqn.jobId(), dqn.artifactVersion(),
                "confirmed", "值班员", "校验拦截验证")).isInstanceOfSatisfying(ResponseStatusException.class,
                failure -> assertThat(failure.getStatusCode().value()).isEqualTo(409));
        assertThatThrownBy(() -> cases.evaluation(replay.id(), fifo.jobId(), dqn.artifactVersion()))
                .isInstanceOfSatisfying(ResponseStatusException.class,
                        failure -> assertThat(failure.getStatusCode().value()).isEqualTo(404));
        cases.review(replay.id(), dqn.jobId(), dqn.artifactVersion(), "rejected", "值班员", "停航期间离港");
        cases.review(replay.id(), fifo.jobId(), fifo.artifactVersion(), "confirmed", "值班员", "已核对回放记录");
        assertThat(cases.view(replay.id()).reviews()).extracting(RecoveryCases.Review::artifactVersion)
                .containsExactly(dqn.artifactVersion(), fifo.artifactVersion());
        assertThatThrownBy(() -> cases.review(replay.id(), fifo.jobId(), fifo.artifactVersion(),
                "confirmed", "值班员", "再次确认")).isInstanceOfSatisfying(ResponseStatusException.class,
                failure -> assertThat(failure.getStatusCode().value()).isEqualTo(409));

        var summary = explanation.explain(replay.id(), List.of("CZ101", "FAKE-9999"));
        assertThat(summary.status()).isEqualTo("partial");
        assertThat(summary.findings()).anySatisfy(finding -> {
            assertThat(finding.text()).contains("CZ101");
            assertThat(finding.evidenceUrl()).isIn(dqn.evidenceUrl(), fifo.evidenceUrl());
        });
        assertThat(summary.findings()).noneMatch(finding -> finding.text().contains("FAKE-9999"));
        assertThat(summary.findings()).extracting(RecoveryExplanation.Finding::text)
                .anyMatch(finding -> finding.contains("缺少 ZGGG"))
                .anyMatch(finding -> finding.contains("无法核实"));
        var artifact = jobs.replayArtifact(dqn.jobId()).orElseThrow().artifact();
        Files.delete(paths.attempt(artifact).resolve(RESULT_FILE));
        assertThat(explanation.explain(replay.id(), null).status()).isEqualTo("tool_error");

        UUID otherBatch = UUID.randomUUID();
        when(analytics.activeBatch()).thenReturn(new AnalyticsService.ActiveBatch(otherBatch, otherBatch));
        var repeated = cases.repeat(replay.id());
        assertThat(repeated.sourceCaseId()).isEqualTo(replay.id());
        assertThat(repeated.batchId()).isEqualTo(replay.batchId()).isNotEqualTo(otherBatch);
        assertThat(repeated.flightSha256()).isEqualTo(replay.flightSha256());
        assertThat(repeated.weatherSha256()).isEqualTo(replay.weatherSha256());
        assertThat(repeated.modelSha256()).isEqualTo(replay.modelSha256());
        assertThat(repeated.dqnJob()).isNotEqualTo(replay.dqnJob());
        assertThat(cases.input(repeated.id())).isEqualTo(input);
        assertThat(cases.view(repeated.id()).reviews()).isEmpty();

        var crew = new DepartmentConstraints.DepartmentInput("机组测试", "crew-v1", "synthetic", replay.batchId(),
                replay.airport(), replay.timezone(), List.of(new DepartmentConstraints.Window("one", END.plusMinutes(1), END.plusHours(1))));
        var ground = new DepartmentConstraints.DepartmentInput("地服测试", "ground-v1", "synthetic", replay.batchId(),
                replay.airport(), replay.timezone(), List.of(new DepartmentConstraints.Window("one", END, END.plusMinutes(1))));
        var departments = new DepartmentConstraints.Inputs(crew, ground, null);
        var departmentReplay = cases.repeatWithDepartments(replay.id(), departments);
        assertThat(departmentReplay.departmentSha256()).hasSize(64);
        assertThat(departmentReplay.sourceCaseId()).isEqualTo(replay.id());
        assertThat(cases.departmentInputs(departmentReplay.id())).isEqualTo(departments);
        assertThat(cases.view(replay.id()).replay().departmentSha256()).isNull();
        assertThat(cases.repeat(departmentReplay.id()).departmentSha256()).isEqualTo(departmentReplay.departmentSha256());
        for (int i = 0; i < 6; i++) {
            var lease = jobs.claim().orElseThrow();
            cases.generate(cases.byJob(lease.jobId()).orElseThrow(), lease);
            assertThat(jobs.complete(lease, null)).isTrue();
        }
        var departmentPlan = cases.view(departmentReplay.id()).candidates().get(1);
        var departmentEvaluation = cases.evaluation(departmentReplay.id(), departmentPlan.jobId(), departmentPlan.artifactVersion());
        assertThat(departmentEvaluation.valid()).isFalse();
        assertThat(departmentEvaluation.metrics()).isEqualTo(baseline.metrics());
        assertThat(departmentEvaluation.issues()).extracting(Issue::code)
                .containsExactly("crew_departure_window_violation", "department_windows_conflict");
        assertThat(departmentEvaluation.departmentAssessment().conflicts()).extracting(DepartmentConstraints.Conflict::flightId)
                .containsExactly("one");
        assertThat(departmentEvaluation.departmentAssessment().coverage()).extracting(DepartmentConstraints.Coverage::missingInput)
                .containsExactly(1, 1);
        assertThatThrownBy(() -> cases.review(departmentReplay.id(), departmentPlan.jobId(), departmentPlan.artifactVersion(),
                "confirmed", "值班员", "测试部门冲突"))
                .isInstanceOfSatisfying(ResponseStatusException.class,
                        failure -> assertThat(failure.getStatusCode().value()).isEqualTo(409));

        var newerPlan = cases.view(repeated.id()).candidates().get(1);
        cases.review(repeated.id(), newerPlan.jobId(), newerPlan.artifactVersion(), "confirmed", "演练员", "重复回放");
        UUID flight = UUID.randomUUID();
        for (var id : List.of(replay.id(), repeated.id())) {
            jdbc.update("""
                    INSERT INTO recovery_case_flight(case_id, record_id, flight_id, flight_version)
                    VALUES (?, 'one', ?, ?)
                    """, id, flight, id.equals(replay.id()) ? 0 : 1);
        }
        var consumer = new RecoveryApplicationEvents(JdbcClient.create(jdbc), cases);
        var transaction = new TransactionTemplate(manager);
        var firstApplied = OffsetDateTime.parse("2025-05-24T12:00:00+08:00");
        var older = new RecoveryApplicationEvents.Event(replay.id(), replay.id(), fifo.artifactVersion(),
                firstApplied, List.of(new RecoveryApplicationEvents.Adjustment(flight, 1L, firstApplied.plusHours(1))));
        var newer = new RecoveryApplicationEvents.Event(repeated.id(), repeated.id(), newerPlan.artifactVersion(),
                firstApplied.plusMinutes(1), List.of(new RecoveryApplicationEvents.Adjustment(flight, 2L, firstApplied.plusHours(2))));
        var invalidVersion = new RecoveryApplicationEvents.Event(repeated.id(), repeated.id(), newerPlan.artifactVersion(),
                newer.appliedAt(), List.of(new RecoveryApplicationEvents.Adjustment(flight, 3L, firstApplied.plusHours(2))));
        assertThatThrownBy(() -> transaction.executeWithoutResult(status -> consumer.receive(invalidVersion)))
                .isInstanceOf(ResponseStatusException.class);
        assertThat(cases.application(repeated.id())).isEmpty();
        for (var event : List.of(newer, newer, older)) {
            transaction.executeWithoutResult(status -> consumer.receive(event));
        }
        assertThat(cases.application(replay.id()).orElseThrow().appliedFlights()).isEqualTo(1);
        assertThat(cases.application(repeated.id()).orElseThrow().artifactVersion()).isEqualTo(newer.artifactVersion());
        assertThat(consumer.latest(flight).version()).isEqualTo(2);
        assertThat(consumer.latest(flight).caseId()).isEqualTo(repeated.id());
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM recovery_application_event", Long.class)).isEqualTo(2);
    }
}
