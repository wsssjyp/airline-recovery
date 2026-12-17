package com.airline.platform.analytics;

import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.annotation.OptBoolean;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;

import static com.airline.platform.analytics.RecoveryEvaluation.Issue;
import static com.airline.platform.analytics.RecoveryEvaluation.PlanRow;

final class DepartureCapacity {
    private static final String LOCAL_SECONDS = "uuuu-MM-dd'T'HH:mm:ss";

    record Window(@JsonFormat(pattern = LOCAL_SECONDS, lenient = OptBoolean.FALSE) LocalDateTime from,
                  @JsonFormat(pattern = LOCAL_SECONDS, lenient = OptBoolean.FALSE) LocalDateTime until,
                  BigDecimal maxDepartures) {}
    record Input(String source, String version, String provenance, UUID batchId, String airport,
                 String timezone, List<Window> windows) {}
    record WindowResult(LocalDateTime from, LocalDateTime until, int maxDepartures, int scheduled, int excess) {}
    record Assessment(String source, String version, String provenance, int assessedDepartures, int outsideWindows,
                      int missingDeparture, List<WindowResult> windows) {}

    static void validate(Input input, RecoveryCases.Replay replay) {
        DepartmentConstraints.validateSource("机场容量", input.source(), input.version(), input.provenance(),
                input.batchId(), input.airport(), input.timezone(), replay);
        if (input.windows() == null || input.windows().isEmpty() || input.windows().size() > 1440) {
            throw new IllegalArgumentException("机场容量须提供 1 至 1440 个离港窗口");
        }
        for (Window window : input.windows()) {
            if (window == null || window.from() == null || window.until() == null || !window.from().isBefore(window.until())
                    || window.from().isBefore(replay.end())) {
                throw new IllegalArgumentException("机场容量窗口须从恢复离港时刻或之后开始，且结束时间须晚于开始时间");
            }
            try {
                int maximum = window.maxDepartures() == null ? -1 : window.maxDepartures().intValueExact();
                if (maximum < 0 || maximum > 1000) {
                    throw new ArithmeticException();
                }
            } catch (ArithmeticException invalid) {
                throw new IllegalArgumentException("机场容量每窗口最大离港数须为 0 至 1000 的整数");
            }
        }
        LocalDateTime previousEnd = replay.end();
        for (Window window : ordered(input)) {
            if (window.from().isBefore(previousEnd)) {
                throw new IllegalArgumentException("机场容量窗口不能重叠");
            }
            previousEnd = window.until();
        }
    }

    static Assessment assess(Input input, List<PlanRow> flights, List<Issue> issues) {
        var proposed = flights.stream().filter(flight -> flight.proposed() != null)
                .sorted(Comparator.comparing(PlanRow::proposed).thenComparing(PlanRow::flightId)).toList();
        List<WindowResult> results = new ArrayList<>();
        int index = 0;
        int assessed = 0;
        for (Window window : ordered(input)) {
            while (index < proposed.size() && proposed.get(index).proposed().isBefore(window.from())) index++;
            int start = index;
            int maximum = window.maxDepartures().intValueExact();
            while (index < proposed.size() && proposed.get(index).proposed().isBefore(window.until())) {
                PlanRow flight = proposed.get(index);
                if (index - start >= maximum) {
                    issues.add(new Issue("departure_capacity_exceeded", flight.flightId(), flight.flightNumber(), null,
                            "方案离港超过该时段恢复航班配额（" + maximum + " 班）"));
                }
                index++;
            }
            int scheduled = index - start;
            assessed += scheduled;
            results.add(new WindowResult(window.from(), window.until(), maximum, scheduled, Math.max(0, scheduled - maximum)));
        }
        return new Assessment(input.source(), input.version(), input.provenance(), assessed,
                proposed.size() - assessed, flights.size() - proposed.size(), results);
    }

    private static List<Window> ordered(Input input) {
        return input.windows().stream().sorted(Comparator.comparing(Window::from)).toList();
    }

    private DepartureCapacity() {}
}
