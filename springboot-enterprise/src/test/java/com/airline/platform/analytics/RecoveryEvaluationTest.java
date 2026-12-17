package com.airline.platform.analytics;

import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.util.List;

import static com.airline.platform.analytics.RecoveryEvaluation.*;
import static org.assertj.core.api.Assertions.assertThat;

class RecoveryEvaluationTest {
    @Test
    void rulesChooseDifferentPrioritiesWithinTheSameFairnessWindow() {
        var start = LocalDateTime.parse("2025-05-24T08:00");
        var end = start.plusHours(3);
        var flights = List.of(new Flight("a","1","ZBAA",start),
                new Flight("b","2","ZSPD",start.plusMinutes(1)),
                new Flight("c","3","ZSPD",start.plusMinutes(2)),
                new Flight("d","4","ZSPD",start.plusMinutes(30)));
        var quota = List.of(new DepartureCapacity.Window(end, end.plusHours(5), java.math.BigDecimal.TEN));
        var input = new Input(flights, 0, 0, quota, "sample", java.util.Map.of(
                "a", new Rotation(null,null,0,List.of(0L)),
                "b", new Rotation(null,null,0,List.of(600L,600L)),
                "c", new Rotation(null,null,0,List.of(9000L,9000L,9000L)),
                "d", new Rotation(null,null,0,List.of(0L,0L,0L,0L))));
        java.util.Map.of(RecoveryStrategy.fifo,"a", RecoveryStrategy.edd,"a",
                RecoveryStrategy.max_propagation,"b", RecoveryStrategy.marginal,"c").forEach((method, first) -> {
            var plan = rotationPlan(input,start,end,1,null,method);
            assertThat(plan.get(0).flight_id()).as(method.name()).isEqualTo(first);
            assertThat(plan.get(3).flight_id()).isEqualTo("d");
            assertThat(evaluate(input,start,end,plan,0,1).valid()).isTrue();
        });
    }

    @Test
    void rotationsSkipBlockedAircraftAndChargeOnlyDownstreamSlackOverruns() {
        var start = LocalDateTime.parse("2025-05-24T08:00");
        var end = start.plusHours(3);
        var flights = List.of(new Flight("a","1","ZBAA",start),
                new Flight("b","2","ZSPD",start.plusMinutes(1)),
                new Flight("c","3","ZSPD",start.plusMinutes(2)));
        var quota = List.of(new DepartureCapacity.Window(end, end.plusHours(5), java.math.BigDecimal.TEN));
        var input = new Input(flights, 0, 0, quota, "sample", java.util.Map.of(
                "a", new Rotation(end.plusMinutes(5), null, 0, List.of(600L)),
                "b", new Rotation(null, null, 0, List.of()),
                "c", new Rotation(null, "a", 7200, List.of())));
        var plan = rotationFifo(input,start,end,1,null);
        assertThat(plan).extracting(ScheduleEntry::flight_id).containsExactly("b","a","c");
        assertThat(plan.get(2).new_time()).isEqualTo(end.plusMinutes(125).toString());
        var checked = evaluate(input,start,end,plan,0,1);
        assertThat(checked.valid()).isTrue();
        assertThat(checked.metrics().propagatedMinutes()).isEqualByComparingTo("175");
        // Delays 179, 185 and 303 minutes, using linear percentile interpolation.
        assertThat(checked.metrics().p95DelayMinutes()).isEqualByComparingTo("291.20");
        assertThat(checked.metrics().maximumDelayMinutes()).isEqualByComparingTo("303");
        var invalid = evaluate(input,start,end,fifo(flights,end,1),0,1);
        assertThat(invalid.issues()).extracting(Issue::code)
                .containsExactly("rotation_not_ready","rotation_not_ready");
        assertThat(invalid.metrics().networkDelayMinutes()).isNull();
    }

    @Test
    void capacityIsSharedByFifoAndValidationAndStopsAtHorizon() {
        var start = LocalDateTime.parse("2025-05-24T08:00");
        var end = start.plusHours(3);
        var flights = List.of(new Flight("a", "1", "ZBAA", start),
                new Flight("b", "2", "ZBAA", start.plusMinutes(1)));
        var windows = List.of(new DepartureCapacity.Window(end, end.plusMinutes(30), java.math.BigDecimal.ZERO),
                new DepartureCapacity.Window(end.plusMinutes(30), end.plusHours(1), java.math.BigDecimal.ONE));
        var input = new Input(flights, 0, 0, windows, "example");
        var plan = fifo(flights, end, null, windows);
        assertThat(plan).hasSize(1);
        assertThat(plan.get(0).new_time()).isEqualTo(end.plusMinutes(30).toString());
        assertThat(evaluate(input, start, end, plan, 0, null).metrics().unresolved()).isOne();
        for (int minute : List.of(15, 31, 60)) {
            var extra = new ScheduleEntry("b", start.plusMinutes(1).toString(), end.plusMinutes(minute).toString());
            assertThat(evaluate(input, start, end, List.of(plan.get(0), extra), 0, null).issues())
                    .extracting(Issue::code).containsExactly("dynamic_capacity");
        }
    }

    @Test
    void carryInIsCountedAtStartAndExcludedFlightsCannotBeScheduled() {
        var start = LocalDateTime.parse("2025-05-24T08:00");
        var end = start.plusHours(3);
        var input = new Input(List.of(
                new Flight("a", "1", "ZBAA", start.minusHours(1), "pending"),
                new Flight("b", "2", "ZBAA", start.plusMinutes(5), "excluded"),
                new Flight("c", "3", "ZBAA", start.plusHours(1), "closure")), 0, 0);
        var cohort = affected(input, start, end);
        assertThat(cohort).extracting(Flight::id).containsExactly("a", "c");
        var missing = evaluate(input, start, end, List.of(), 0, 2, java.util.Set.of("a"));
        assertThat(missing.valid()).isFalse();
        assertThat(missing.issues().get(0).message()).contains("超出模型机场图");
        var plan = fifo(cohort, end, 2);
        var result = evaluate(input, start, end, plan, 0, 2);
        assertThat(result.valid()).isTrue();
        assertThat(result.backlog()).startsWith(new BacklogPoint(start, 1));
        assertThat(result.metrics().peakBacklog()).isEqualTo(2);
        plan.add(new ScheduleEntry("b", start.plusMinutes(5).toString(), end.plusHours(1).toString()));
        assertThat(evaluate(input, start, end, plan, 0, 2).issues())
                .extracting(Issue::code).containsExactly("outside_affected_cohort");
    }

    @Test
    void configuredSpacingAppliesToRecoveredFlightsAndSurvivesUnorderedModelOutput() {
        var start = LocalDateTime.parse("2025-05-24T08:00:00");
        var end = start.plusHours(3);
        var flights = List.of(new Flight("1", "ZH101", "ZBAA", start),
                new Flight("2", "ZH102", "ZSPD", start), new Flight("3", "ZH103", "ZUCK", start));
        var input = new Input(flights, 0, 0);
        var proposals = List.of(new ScheduleEntry("3", start.toString(), end.plusMinutes(3).toString()),
                new ScheduleEntry("1", start.toString(), end.toString()),
                new ScheduleEntry("2", start.toString(), end.plusMinutes(1).toString()));

        var constrained = evaluate(input, start, end, proposals, 0, 2);
        assertThat(constrained.valid()).isFalse();
        assertThat(constrained.validatorVersion()).isEqualTo(SPACING_VALIDATOR_VERSION);
        assertThat(constrained.issues()).extracting(Issue::code).containsExactly("departure_spacing_violation");
        assertThat(constrained.issues()).extracting(Issue::flightId).containsExactly("2");
        assertThat(evaluate(input, start, end, proposals, 0, null).valid()).isTrue();

        var baseline = evaluate(input, start, end, fifo(flights, end, 2), 0, 2);
        assertThat(baseline.valid()).isTrue();
        assertThat(baseline.flights()).extracting(PlanRow::proposed).containsExactly(end, end.plusMinutes(2), end.plusMinutes(4));
    }
}
