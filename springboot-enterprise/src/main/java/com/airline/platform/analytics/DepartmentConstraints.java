package com.airline.platform.analytics;

import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.OptBoolean;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static com.airline.platform.analytics.RecoveryEvaluation.*;

final class DepartmentConstraints {
    static final String FILE = "department-inputs.json";
    static final String VERSION = "department-departure-window-v1";
    private static final String LOCAL_SECONDS = "uuuu-MM-dd'T'HH:mm:ss";

    record Window(String flightId,
                  @JsonFormat(pattern = LOCAL_SECONDS, lenient = OptBoolean.FALSE) LocalDateTime from,
                  @JsonFormat(pattern = LOCAL_SECONDS, lenient = OptBoolean.FALSE) LocalDateTime until) {}
    record DepartmentInput(String source, String version, String provenance, UUID batchId, String airport,
                           String timezone, List<Window> windows) {}
    record Inputs(DepartmentInput crew, DepartmentInput ground,
                  @JsonInclude(JsonInclude.Include.NON_NULL) DepartureCapacity.Input capacity) {}
    record Coverage(String department, String source, String version, String provenance,
                    int assessed, int missingInput, int missingDeparture) {}
    record Violation(String department, String flightId, String flightNumber, LocalDateTime proposed, Window window) {}
    record Conflict(String flightId, String flightNumber, Window crew, Window ground) {}
    record Assessment(String version, List<Coverage> coverage, List<Violation> violations, List<Conflict> conflicts,
                      @JsonInclude(JsonInclude.Include.NON_NULL) DepartureCapacity.Assessment capacity) {}

    static void validate(Inputs inputs, RecoveryCases.Replay replay, List<Flight> flights) {
        if (inputs == null || (inputs.crew() == null && inputs.ground() == null && inputs.capacity() == null)) {
            throw new IllegalArgumentException("至少提供一份机组、地服或机场容量数据");
        }
        Set<String> eligible = new HashSet<>();
        flights.forEach(flight -> eligible.add(flight.id()));
        validateInput("机组", inputs.crew(), replay, eligible);
        validateInput("地服", inputs.ground(), replay, eligible);
        if (inputs.capacity() != null) DepartureCapacity.validate(inputs.capacity(), replay);
    }

    private static void validateInput(String department, DepartmentInput input, RecoveryCases.Replay replay, Set<String> eligible) {
        if (input == null) return;
        validateSource(department, input.source(), input.version(), input.provenance(), input.batchId(), input.airport(),
                input.timezone(), replay);
        if (input.windows() == null || input.windows().isEmpty() || input.windows().size() > eligible.size()) {
            throw new IllegalArgumentException(department + "数据须包含至少一个窗口，条数不能超过受影响航班数");
        }
        Set<String> seen = new HashSet<>();
        for (Window window : input.windows()) {
            if (window == null || !eligible.contains(window.flightId())) {
                throw new IllegalArgumentException(department + "窗口引用了受影响航班中不存在的记录编号");
            }
            if (!seen.add(window.flightId())) {
                throw new IllegalArgumentException(department + "窗口重复引用记录 " + window.flightId());
            }
            if (window.from() == null || window.until() == null || !window.from().isBefore(window.until())) {
                throw new IllegalArgumentException(department + "窗口的结束时间须晚于开始时间，记录 " + window.flightId());
            }
        }
    }

    static void validateSource(String department, String source, String version, String provenance, UUID batchId,
                               String airport, String timezone, RecoveryCases.Replay replay) {
        if (source == null || source.isBlank() || source.length() > 120 || version == null || version.isBlank()
                || version.length() > 80 || !("provided".equals(provenance) || "synthetic".equals(provenance))) {
            throw new IllegalArgumentException(department + "数据须有来源、版本和来源类型（provided 或 synthetic）");
        }
        if (!replay.batchId().equals(batchId) || !replay.airport().equals(airport) || !replay.timezone().equals(timezone)) {
            throw new IllegalArgumentException(department + "数据的数据批次、机场和时区须与来源案例一致");
        }
    }

    static Evaluation apply(Inputs inputs, Evaluation replay) {
        List<Violation> violations = new ArrayList<>();
        List<Conflict> conflicts = new ArrayList<>();
        Map<String, Window> crew = lookup(inputs.crew());
        Map<String, Window> ground = lookup(inputs.ground());
        List<Coverage> coverage = List.of(
                coverage("crew", inputs.crew(), crew, replay.flights(), violations),
                coverage("ground", inputs.ground(), ground, replay.flights(), violations));
        for (PlanRow flight : replay.flights()) {
            Window crewWindow = crew.get(flight.flightId());
            Window groundWindow = ground.get(flight.flightId());
            if (crewWindow != null && groundWindow != null && (!crewWindow.from().isBefore(groundWindow.until())
                    || !groundWindow.from().isBefore(crewWindow.until()))) {
                conflicts.add(new Conflict(flight.flightId(), flight.flightNumber(), crewWindow, groundWindow));
            }
        }

        List<Issue> issues = new ArrayList<>(replay.issues());
        for (Violation violation : violations) {
            String department = violation.department().equals("crew") ? "机组" : "地服";
            issues.add(new Issue(violation.department() + "_departure_window_violation", violation.flightId(),
                    violation.flightNumber(), null, "方案离港时间超出" + department + "提供的窗口"));
        }
        for (Conflict conflict : conflicts) {
            issues.add(new Issue("department_windows_conflict", conflict.flightId(), conflict.flightNumber(), null,
                    "机组与地服提供的离港窗口没有交集"));
        }
        List<String> unassessed = new ArrayList<>(replay.unassessedConstraints());
        unassessed.remove("机组");
        unassessed.add("机组完整排班与执勤");
        unassessed.add("地服资源排班");
        for (Coverage item : coverage) {
            if (item.missingInput() > 0 || item.missingDeparture() > 0) {
                unassessed.add(item.department().equals("crew") ? "部分机组离港窗口" : "部分地服离港窗口");
            }
        }
        var capacity = inputs.capacity() == null ? null : DepartureCapacity.assess(inputs.capacity(), replay.flights(), issues);
        if (capacity != null && (capacity.outsideWindows() > 0 || capacity.missingDeparture() > 0)) {
            unassessed.add("部分恢复航班离港配额");
        }
        return new Evaluation(replay.validatorVersion(), issues.isEmpty(), replay.metrics(), replay.flights(),
                replay.backlog(), issues, unassessed, replay.generationMillis(),
                new Assessment(VERSION, coverage, violations, conflicts, capacity));
    }

    private static Map<String, Window> lookup(DepartmentInput input) {
        Map<String, Window> windows = new HashMap<>();
        if (input != null) input.windows().forEach(window -> windows.put(window.flightId(), window));
        return windows;
    }

    private static Coverage coverage(String department, DepartmentInput input, Map<String, Window> windows,
                                     List<PlanRow> flights, List<Violation> violations) {
        if (input == null) return new Coverage(department, null, null, null, 0, flights.size(), 0);
        int assessed = 0;
        int missingDeparture = 0;
        for (PlanRow flight : flights) {
            Window window = windows.get(flight.flightId());
            if (window == null) continue;
            if (flight.proposed() == null) {
                missingDeparture++;
                continue;
            }
            assessed++;
            if (flight.proposed().isBefore(window.from()) || !flight.proposed().isBefore(window.until())) {
                violations.add(new Violation(department, flight.flightId(), flight.flightNumber(), flight.proposed(), window));
            }
        }
        return new Coverage(department, input.source(), input.version(), input.provenance(), assessed,
                flights.size() - windows.size(), missingDeparture);
    }

    private DepartmentConstraints() {}
}
