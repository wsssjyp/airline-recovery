package com.airline.platform.analytics;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Function;
import java.util.stream.Collectors;

final class RecoveryEvaluation {
    static final String FIFO_VERSION = "fifo-one-departure-per-minute-v1";
    static final String FIFO_SPACING_VERSION = "fifo-departure-spacing-v2";
    static final String VALIDATOR_VERSION = "departure-closure-v1";
    static final String SPACING_VALIDATOR_VERSION = "departure-closure-spacing-v2";
    static final String RESULT_FILE = "evaluation.json";
    static final List<String> UNASSESSED = List.of("机组", "机位", "旅客", "飞机轮转", "机场实际放行容量", "天气运行限制");

    record Flight(String id, String number, String destination, LocalDateTime planned, String cohort) {
        Flight(String id, String number, String destination, LocalDateTime planned) {
            this(id, number, destination, planned, null);
        }

        boolean affectedBy(LocalDateTime start, LocalDateTime end) {
            // Legacy case snapshots only included scheduled times.
            if (cohort == null) return inClosure(planned, start, end);
            return switch (cohort) {
                case "pending" -> planned.isBefore(start);
                case "closure" -> inClosure(planned, start, end);
                case "excluded" -> false;
                default -> throw new IllegalArgumentException("未知的恢复航班分类");
            };
        }
    }
    record Rotation(LocalDateTime ready, String predecessor, long lagSeconds, List<Long> slackSeconds) {
        LocalDateTime earliest(LocalDateTime end, Map<String, LocalDateTime> scheduled) {
            var t = ready == null || ready.isBefore(end) ? end : ready;
            if (predecessor == null) return t;
            var prior = scheduled.get(predecessor);
            if (prior == null) return null;
            var returnTime = prior.plusSeconds(lagSeconds);
            return returnTime.isAfter(t) ? returnTime : t;
        }
    }

    record Input(List<Flight> flights, int weatherSlots, int weatherReports,
                 List<DepartureCapacity.Window> dynamicCapacity, String outlookSha256, Map<String, Rotation> rotations) {
        Input(List<Flight> flights, int slots, int reports, List<DepartureCapacity.Window> capacity, String hash) {
            this(flights, slots, reports, capacity, hash, null);
        }
        Input(List<Flight> flights, int weatherSlots, int weatherReports) {
            this(flights, weatherSlots, weatherReports, null, null);
        }
    }
    record ScheduleEntry(String flight_id, String original_time, String new_time) {}
    record Issue(String code, String flightId, String flightNumber, Integer scheduleRow, String message) {}
    record PlanRow(String flightId, String flightNumber, String destination, LocalDateTime planned,
                   LocalDateTime proposed, BigDecimal shiftMinutes) {}
    record BacklogPoint(LocalDateTime at, int pending) {}
    record Metrics(int affected, int adjusted, int proposed, int unmatchedScheduleRows, BigDecimal totalShiftMinutes,
                   int peakBacklog, int unresolved, BigDecimal propagatedMinutes, BigDecimal networkDelayMinutes,
                   BigDecimal p95DelayMinutes, BigDecimal maximumDelayMinutes) {}
    record Evaluation(String validatorVersion, boolean valid, Metrics metrics, List<PlanRow> flights,
                      List<BacklogPoint> backlog, List<Issue> issues, List<String> unassessedConstraints,
                      long generationMillis, DepartmentConstraints.Assessment departmentAssessment) {}

    static List<Flight> affected(Input input, LocalDateTime start, LocalDateTime end) {
        return input.flights().stream().filter(flight -> flight.affectedBy(start, end))
                .sorted(Comparator.comparing(Flight::planned).thenComparing(Flight::id)).toList();
    }

    static List<ScheduleEntry> fifo(List<Flight> affected, LocalDateTime end, Integer spacing) {
        return fifo(affected, end, spacing, null);
    }

    static List<ScheduleEntry> fifo(List<Flight> affected, LocalDateTime end, Integer spacing,
                                    List<DepartureCapacity.Window> capacity) {
        List<ScheduleEntry> entries = new ArrayList<>();
        int slot = 0, used = 0;
        LocalDateTime next = end;
        for (Flight flight : affected) {
            if (capacity != null) {
                while (slot < capacity.size()) {
                    var window = capacity.get(slot);
                    if (next.isBefore(window.from())) next = window.from();
                    if (next.isBefore(window.until()) && used < window.maxDepartures().intValueExact()) break;
                    slot++;
                    used = 0;
                }
                if (slot == capacity.size()) break;
                used++;
            }
            entries.add(new ScheduleEntry(flight.id(), flight.planned().toString(), next.toString()));
            next = next.plusMinutes(spacing == null ? 1 : spacing);
        }
        return entries;
    }

    // Keep original planned order for ties, skip aircraft still in transit.
    static List<ScheduleEntry> rotationFifo(Input input, LocalDateTime start, LocalDateTime end,
                                             Integer spacing, DepartmentConstraints.Inputs departments) {
        return rotationPlan(input, start, end, spacing, departments, RecoveryStrategy.fifo);
    }

    static List<ScheduleEntry> rotationPlan(Input input, LocalDateTime start, LocalDateTime end,
                                            Integer spacing, DepartmentConstraints.Inputs departments,
                                            RecoveryStrategy strategy) {
        if (strategy == RecoveryStrategy.dqn) throw new IllegalArgumentException("DQN requires model inference");
        var bypassed = new HashMap<String, Integer>();
        var pending = new ArrayList<>(affected(input, start, end));
        var scheduled = new HashMap<String, LocalDateTime>();
        var entries = new ArrayList<ScheduleEntry>();
        var windows = new HashMap<String, List<DepartmentConstraints.Window>>();
        var quota = new HashMap<DepartureCapacity.Window, Integer>();
        if (departments != null) {
            for (var source : new DepartmentConstraints.DepartmentInput[]{departments.crew(), departments.ground()}) {
                if (source != null) for (var w : source.windows()) {
                    windows.computeIfAbsent(w.flightId(), k -> new ArrayList<>()).add(w);
                }
            }
            if (departments.capacity() != null) for (var w : departments.capacity().windows()) {
                quota.put(w, w.maxDepartures().intValueExact());
            }
        }
        LocalDateTime next = end;
        for (var slot : input.dynamicCapacity()) {
            if (next.isBefore(slot.from())) next = slot.from();
            for (int n = 0; n < slot.maxDepartures().intValueExact(); n++) {
                var blocked = blockedWindows(quota);
                var eligible = new ArrayList<Flight>();
                var first = slot.until();
                for (var f : pending) {
                    var ready = input.rotations().get(f.id()).earliest(next, scheduled);
                    if (ready == null) continue;
                    var until = slot.until();
                    for (var w : windows.getOrDefault(f.id(), List.of())) {
                        if (ready.isBefore(w.from())) ready = w.from();
                        if (until.isAfter(w.until())) until = w.until();
                    }
                    for (var w : blocked) {
                        if (!ready.isBefore(w.from()) && ready.isBefore(w.until())) ready = w.until();
                    }
                    if (!ready.isBefore(until) || ready.isAfter(first)) continue;
                    if (ready.isBefore(first)) {
                        eligible.clear();
                        first = ready;
                    }
                    eligible.add(f);
                }
                if (eligible.isEmpty()) break;
                Flight chosen = choose(strategy, eligible, first, spacing == null ? 1 : spacing,
                        input.rotations(), windows, bypassed);
                for (var item : quota.entrySet()) {
                    var w = item.getKey();
                    if (!first.isBefore(w.from()) && first.isBefore(w.until())) item.setValue(item.getValue()-1);
                }
                pending.remove(chosen);
                scheduled.put(chosen.id(), first);
                entries.add(new ScheduleEntry(chosen.id(), chosen.planned().toString(), first.toString()));
                next = first.plusMinutes(spacing == null ? 1 : spacing);
            }
            if (pending.isEmpty()) break;
        }
        return entries;
    }

    private static Flight choose(RecoveryStrategy method, List<Flight> eligible, LocalDateTime time, int spacing,
                                 Map<String, Rotation> rotations, Map<String, List<DepartmentConstraints.Window>> windows,
                                 Map<String, Integer> bypassed) {
        // FIFO preserves the historical baseline. The other rules mirror FairDispatch's
        // shortlist, last-chance protection, stable ties and overtake limits.
        if (method == RecoveryStrategy.fifo) return eligible.get(0);
        Function<Flight, LocalDateTime> deadline = f -> windows.getOrDefault(f.id(), List.of()).stream()
                .map(DepartmentConstraints.Window::until).min(LocalDateTime::compareTo).orElse(LocalDateTime.MAX);
        if (!windows.isEmpty()) eligible.sort(Comparator.comparing(deadline));
        Flight head = eligible.get(0);
        if (!time.plusMinutes(spacing).isBefore(deadline.apply(head))) return head;
        int best = 0;
        long score = Long.MIN_VALUE;
        for (int i = 0; i < Math.min(10, eligible.size()); i++) {
            Flight f = eligible.get(i);
            if (!f.planned().isAfter(head.planned().plusMinutes(15))) {
                long delay = Duration.between(f.planned(), time).getSeconds();
                var slack = rotations.get(f.id()).slackSeconds();
                long value = switch (method) {
                    case edd -> slack.isEmpty() ? Long.MIN_VALUE : delay - slack.get(0);
                    case max_propagation -> propagation(slack, delay);
                    case marginal -> propagation(slack, delay + 1800) - propagation(slack, delay);
                    default -> throw new IllegalArgumentException("Unknown rule");
                };
                if (value > score) {
                    score = value;
                    best = i;
                }
            }
            if (bypassed.getOrDefault(f.id(), 0) >= 3) break;
        }
        for (int i = 0; i < best; i++) bypassed.merge(eligible.get(i).id(), 1, Integer::sum);
        return eligible.get(best);
    }

    private static long propagation(List<Long> slack, long delay) {
        return slack.stream().mapToLong(s -> Math.max(0L, delay - s)).sum();
    }

    private static List<DepartureCapacity.Window> blockedWindows(Map<DepartureCapacity.Window, Integer> quota) {
        return quota.keySet().stream().filter(w -> quota.get(w) == 0)
                .sorted(Comparator.comparing(DepartureCapacity.Window::from)).toList();
    }

    static Evaluation evaluate(Input input, LocalDateTime start, LocalDateTime end,
                               List<ScheduleEntry> schedule, long generationMillis, Integer spacing) {
        return evaluate(input, start, end, schedule, generationMillis, spacing, Set.of());
    }

    static Evaluation evaluate(Input input, LocalDateTime start, LocalDateTime end,
                               List<ScheduleEntry> schedule, long generationMillis, Integer spacing,
                               Set<String> outsideGraph) {
        List<Flight> affected = affected(input, start, end);
        Map<String, Flight> allFlights = input.flights().stream()
                .collect(Collectors.toMap(Flight::id, Function.identity()));
        Map<String, Integer> counts = new HashMap<>();
        schedule.forEach(entry -> counts.merge(entry.flight_id(), 1, Integer::sum));
        Map<String, LocalDateTime> proposals = new HashMap<>();
        List<Issue> issues = new ArrayList<>();
        int unmatched = 0;
        for (int index = 0; index < schedule.size(); index++) {
            ScheduleEntry entry = schedule.get(index);
            Flight flight = allFlights.get(entry.flight_id());
            LocalDateTime original = time(entry.original_time());
            LocalDateTime proposed = time(entry.new_time());
            String code;
            String message;
            if (flight == null) {
                code = "unknown_flight_id";
                message = "输入批次中找不到该离港航班记录";
            } else if (counts.get(flight.id()) > 1) {
                code = "duplicate_schedule_id";
                message = "同一航班记录出现多条调度指令";
            } else if (!flight.affectedBy(start, end)) {
                code = "outside_affected_cohort";
                message = "该航班不属于本次待恢复集合";
            } else if (!flight.planned().equals(original) || proposed == null) {
                code = "invalid_schedule_time";
                message = "原计划时间与输入不一致，或方案离港时间无效";
            } else {
                proposals.put(flight.id(), proposed);
                if (inClosure(proposed, start, end)) {
                    issues.add(new Issue("departure_in_closure", flight.id(), flight.number(), index + 1,
                            "方案安排该航班在停航窗口内离港"));
                } else if (proposed.isBefore(start)) {
                    issues.add(new Issue("departure_before_plan", flight.id(), flight.number(), index + 1,
                            "方案将该航班提前至停航窗口开始前"));
                }
                continue;
            }
            unmatched++;
            issues.add(new Issue(code, entry.flight_id(), flight == null ? null : flight.number(), index + 1, message));
        }

        if (input.dynamicCapacity() != null) {
            Map<DepartureCapacity.Window, Integer> used = new HashMap<>();
            proposals.entrySet().stream().sorted(Map.Entry.<String, LocalDateTime>comparingByValue()
                    .thenComparing(Map.Entry.comparingByKey())).forEach(entry -> {
                var window = input.dynamicCapacity().stream().filter(w -> !entry.getValue().isBefore(w.from())
                        && entry.getValue().isBefore(w.until())).findFirst().orElse(null);
                if (window == null || used.merge(window, 1, Integer::sum) > window.maxDepartures().intValueExact()) {
                    Flight flight = allFlights.get(entry.getKey());
                    issues.add(new Issue("dynamic_capacity", flight.id(), flight.number(), null,
                            "离港时间超出预测范围或超过该时段估算放行配额"));
                }
            });
        }
        if (spacing != null || input.dynamicCapacity() != null) {
            verifySpacing(allFlights, proposals, end, spacing == null ? 1 : spacing, issues);
        }
        List<PlanRow> rows = new ArrayList<>();
        TreeMap<LocalDateTime, Integer> changes = new TreeMap<>();
        changes.put(start, 0);
        changes.put(end, 0);
        long totalShiftSeconds = 0;
        int adjusted = 0;
        for (Flight flight : affected) {
            LocalDateTime proposed = proposals.get(flight.id());
            Long shiftSeconds = proposed == null ? null : Duration.between(flight.planned(), proposed).getSeconds();
            rows.add(new PlanRow(flight.id(), flight.number(), flight.destination(), flight.planned(), proposed,
                    shiftSeconds == null ? null : minutes(shiftSeconds)));
            if (proposed == null) {
                String reason = outsideGraph.contains(flight.id())
                        ? "航线超出模型机场图覆盖范围，缺少离港安排" : "受影响航班缺少可关联的离港安排";
                issues.add(new Issue("missing_assignment", flight.id(), flight.number(), null, reason));
            } else {
                totalShiftSeconds += Math.abs(shiftSeconds);
                adjusted += proposed.equals(flight.planned()) ? 0 : 1;
            }
            if (proposed == null || proposed.isAfter(flight.planned())) {
                changes.merge(flight.planned().isBefore(start) ? start : flight.planned(), 1, Integer::sum);
                if (proposed != null) {
                    changes.merge(proposed, -1, Integer::sum);
                }
            }
        }
        List<BacklogPoint> backlog = new ArrayList<>();
        int pending = 0;
        int peak = 0;
        for (var change : changes.entrySet()) {
            pending += change.getValue();
            peak = Math.max(peak, pending);
            backlog.add(new BacklogPoint(change.getKey(), pending));
        }
        BigDecimal propagated = null, combined = null;
        if (input.rotations() != null) {
            long downstream = 0;
            for (var f : affected) {
                var t = proposals.get(f.id());
                if (t == null) continue;
                var rule = input.rotations().get(f.id());
                var ready = rule.earliest(end, proposals);
                if (ready == null || t.isBefore(ready)) {
                    issues.add(new Issue("rotation_not_ready", f.id(), f.number(), null, "前序航段或过站准备尚未完成"));
                }
                long delay = Duration.between(f.planned(), t).getSeconds();
                downstream += propagation(rule.slackSeconds(), delay);
            }
            if (issues.isEmpty()) {
                propagated = minutes(downstream);
                combined = minutes(totalShiftSeconds + downstream);
            }
        }
        BigDecimal p95 = null, maximum = null;
        if (issues.isEmpty() && !rows.isEmpty()) {
            var seconds = rows.stream().mapToLong(r -> Duration.between(r.planned(), r.proposed()).getSeconds())
                    .sorted().toArray();
            int rank = (seconds.length - 1) * 95;
            int lower = rank / 100, fraction = rank % 100;
            long scaled = seconds[lower] * (100 - fraction) + seconds[(rank + 99) / 100] * fraction;
            p95 = BigDecimal.valueOf(scaled).divide(BigDecimal.valueOf(6000), 2, RoundingMode.HALF_UP);
            maximum = minutes(seconds[seconds.length - 1]);
        }
        return new Evaluation(input.rotations() != null ? "departure-rotation-v4" :
                input.dynamicCapacity() != null ? "departure-capacity-v3" : spacing == null ? VALIDATOR_VERSION : SPACING_VALIDATOR_VERSION, issues.isEmpty(),
                new Metrics(affected.size(), adjusted, proposals.size(), unmatched, minutes(totalShiftSeconds),
                        peak, affected.size() - proposals.size(), propagated, combined, p95, maximum), rows, backlog, issues,
                        input.rotations() == null ? UNASSESSED : UNASSESSED.stream()
                                .map(v -> v.equals("飞机轮转") ? "跨日、断链及临时换机轮转" : v).toList(), generationMillis, null);
    }

    private static void verifySpacing(Map<String, Flight> flights, Map<String, LocalDateTime> proposals,
                                      LocalDateTime end, int spacing, List<Issue> issues) {
        var departures = proposals.entrySet().stream().filter(entry -> !entry.getValue().isBefore(end))
                .sorted(Map.Entry.<String, LocalDateTime>comparingByValue().thenComparing(Map.Entry.comparingByKey()))
                .toList();
        for (int index = 1; index < departures.size(); index++) {
            var previous = departures.get(index - 1);
            var current = departures.get(index);
            if (current.getValue().isBefore(previous.getValue().plusMinutes(spacing))) {
                Flight flight = flights.get(current.getKey());
                issues.add(new Issue("departure_spacing_violation", flight.id(), flight.number(), null,
                        "与上一班恢复离港的间隔不足 " + spacing + " 分钟"));
            }
        }
    }

    private static boolean inClosure(LocalDateTime time, LocalDateTime start, LocalDateTime end) {
        return !time.isBefore(start) && time.isBefore(end);
    }

    private static LocalDateTime time(String value) {
        try {
            return value == null ? null : LocalDateTime.parse(value.replace(' ', 'T'));
        } catch (DateTimeParseException malformed) {
            return null;
        }
    }

    private static BigDecimal minutes(long seconds) {
        return BigDecimal.valueOf(seconds).divide(BigDecimal.valueOf(60), 2, RoundingMode.HALF_UP);
    }

    private RecoveryEvaluation() {}
}
