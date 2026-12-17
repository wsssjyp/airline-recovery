package com.airline.platform.analytics;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

import static com.airline.platform.analytics.DepartmentConstraints.*;
import static com.airline.platform.analytics.RecoveryEvaluation.*;
import static org.assertj.core.api.Assertions.*;

class DepartmentConstraintsTest {
    private static final LocalDateTime START = LocalDateTime.parse("2025-05-24T08:00:00");
    private static final LocalDateTime END = START.plusHours(3);
    private static final UUID BATCH = UUID.randomUUID();
    private static final List<Flight> FLIGHTS = List.of(new Flight("a", "CZ101", "ZBAA", START),
            new Flight("b", "CZ102", "ZSPD", START));
    private static final RecoveryCases.Replay CASE = new RecoveryCases.Replay(UUID.randomUUID(), BATCH, "ZGGG", "Asia/Shanghai",
            START, END, null, null, null, null, null, null, null, null, null, null);

    @Test
    void distinguishesMissingInputFromMissingDepartureAndUsesHalfOpenWindows() {
        var crew = input(BATCH, new Window("a", END, END.plusMinutes(1)), new Window("b", END, END.plusMinutes(2)));
        var inputs = new Inputs(crew, null, null);
        validate(inputs, CASE, FLIGHTS);
        var schedule = List.of(new ScheduleEntry("a", START.toString(), END.toString()));
        var first = apply(inputs, evaluate(new Input(FLIGHTS, 0, 0), START, END, schedule, 0, null));
        assertThat(first.departmentAssessment().violations()).isEmpty();
        assertThat(first.departmentAssessment().coverage().get(0).assessed()).isEqualTo(1);
        assertThat(first.departmentAssessment().coverage().get(0).missingDeparture()).isEqualTo(1);
        assertThat(first.departmentAssessment().coverage().get(1).missingInput()).isEqualTo(2);

        var boundary = List.of(new ScheduleEntry("a", START.toString(), END.plusMinutes(1).toString()),
                new ScheduleEntry("b", START.toString(), END.plusMinutes(1).toString()));
        var second = apply(inputs, evaluate(new Input(FLIGHTS, 0, 0), START, END, boundary, 0, null));
        assertThat(second.departmentAssessment().violations()).extracting(Violation::flightId).containsExactly("a");
        assertThat(second.valid()).isFalse();

        var incomplete = new Inputs(input(BATCH, new Window("a", END, END.plusHours(1))), null, null);
        var partial = apply(incomplete, evaluate(new Input(FLIGHTS, 0, 0), START, END, fifo(FLIGHTS, END, null), 0, null));
        assertThat(partial.valid()).isTrue();
        assertThat(partial.unassessedConstraints()).contains("部分机组离港窗口", "部分地服离港窗口");
    }

    @Test
    void rejectsWrongBatchAndUntraceableOrDuplicateFlightWindows() {
        var window = new Window("a", END, END.plusMinutes(1));
        assertThatThrownBy(() -> validate(new Inputs(input(UUID.randomUUID(), window), null, null), CASE, FLIGHTS))
                .isInstanceOf(IllegalArgumentException.class).hasMessageContaining("数据批次");
        assertThatThrownBy(() -> validate(new Inputs(input(BATCH, window, window), null, null), CASE, FLIGHTS))
                .isInstanceOf(IllegalArgumentException.class).hasMessageContaining("重复");
        assertThatThrownBy(() -> validate(new Inputs(input(BATCH, new Window("unknown", END, END.plusMinutes(1))), null, null),
                CASE, FLIGHTS))
                .isInstanceOf(IllegalArgumentException.class).hasMessageContaining("不存在的记录编号");
    }

    @Test
    void airportQuotaUsesHalfOpenWindowsAndMarksCoverageGaps() {
        var first = new DepartureCapacity.Window(END, END.plusMinutes(1), BigDecimal.ZERO);
        var second = new DepartureCapacity.Window(END.plusMinutes(1), END.plusMinutes(2), BigDecimal.ONE);
        var capacity = new DepartureCapacity.Input("放行", "v1", "synthetic", BATCH, "ZGGG", "Asia/Shanghai",
                List.of(second, first));
        var inputs = new Inputs(null, null, capacity);
        validate(inputs, CASE, FLIGHTS);
        var schedule = fifo(FLIGHTS, END, 1);
        var evaluated = apply(inputs, evaluate(new Input(FLIGHTS, 0, 0), START, END, schedule, 0, null));
        assertThat(evaluated.valid()).isFalse();
        assertThat(evaluated.issues()).extracting(Issue::flightId).containsExactly("a");
        assertThat(evaluated.departmentAssessment().capacity().windows()).extracting(DepartureCapacity.WindowResult::excess)
                .containsExactly(1, 0);
        var sparse = new Inputs(null, null, new DepartureCapacity.Input("放行", "v1", "synthetic", BATCH,
                "ZGGG", "Asia/Shanghai", List.of(second)));
        var partial = apply(sparse, evaluate(new Input(FLIGHTS, 0, 0), START, END, schedule, 0, null));
        assertThat(partial.valid()).isTrue();
        assertThat(partial.departmentAssessment().capacity().outsideWindows()).isEqualTo(1);
        assertThat(partial.unassessedConstraints()).contains("部分恢复航班离港配额");
        var overlapping = new Inputs(null, null, new DepartureCapacity.Input("放行", "v1", "synthetic", BATCH,
                "ZGGG", "Asia/Shanghai", List.of(first, first)));
        assertThatThrownBy(() -> validate(overlapping, CASE, FLIGHTS)).hasMessageContaining("不能重叠");
    }

    @Test
    void windowTimeRequiresAnUnambiguousLocalTimestamp() throws Exception {
        var mapper = new ObjectMapper().findAndRegisterModules();
        var input = """
                {"flightId":"a","from":"2025-05-24T11:00:00","until":"2025-05-24T11:01:00"}
                """;
        assertThat(mapper.readValue(input, Window.class).from()).isEqualTo(END);
        assertThatThrownBy(() -> mapper.readValue(input.replace("11:00:00", "11:00:00Z"), Window.class))
                .isInstanceOf(JsonProcessingException.class);
    }

    private DepartmentInput input(UUID batch, Window... windows) {
        return new DepartmentInput("来源", "v1", "synthetic", batch, "ZGGG", "Asia/Shanghai", List.of(windows));
    }
}
