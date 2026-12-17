package com.airline.platform.analytics;

import org.springframework.stereotype.Service;
import org.springframework.dao.DataAccessException;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import static com.airline.platform.analytics.RecoveryCases.*;
import static com.airline.platform.analytics.RecoveryEvaluation.*;

@Service
final class RecoveryExplanation {
    private final RecoveryCases queries;

    RecoveryExplanation(RecoveryCases queries) {
        this.queries = queries;
    }

    record Finding(String status, String text, String evidenceUrl) {}
    record Summary(String status, List<Finding> findings) {}

    Summary explain(UUID id, List<String> references) {
        if (references != null && (references.size() > 10 || references.stream()
                .anyMatch(value -> value == null || value.isBlank() || value.length() > 100))) {
            throw new IllegalArgumentException("可查询最多 10 个航班号或航班记录编号");
        }
        List<Finding> findings = new ArrayList<>();
        View view;
        try {
            view = queries.view(id);
        } catch (IOException | ResponseStatusException | DataAccessException failure) {
            return new Summary("tool_error", List.of(new Finding("tool_error", "读取案例和输入证据失败", null)));
        }
        findings.add(new Finding("verified", "该案例有 %d 班受影响离港航班。".formatted(view.affected()), view.inputUrl()));
        if (view.weatherReports() == 0) {
            findings.add(new Finding("missing", "输入中缺少 " + view.replay().airport() + " 机场该日天气观测。", view.inputUrl()));
        }

        List<CandidateEvidence> evidence = new ArrayList<>();
        for (Candidate candidate : view.candidates()) {
            String label = RecoveryStrategy.valueOf(candidate.method()).label;
            String jobUrl = "/api/analytics/jobs/" + candidate.jobId();
            if (candidate.evidenceUrl() == null) {
                String status = candidate.status().equals("failed") ? "tool_error" : "missing";
                findings.add(new Finding(status, label + "方案暂不可用。" + candidate.statusMessage(), jobUrl));
                continue;
            }
            try {
                Evaluation result = queries.evaluation(id, candidate.jobId(), candidate.artifactVersion());
                Metrics metrics = result.metrics();
                evidence.add(new CandidateEvidence(label, candidate.evidenceUrl(), result));
                findings.add(new Finding("verified", ("%s 调整 %d 班，总调时 %s 分钟，峰值积压 %d 班。%s")
                        .formatted(label, metrics.adjusted(), metrics.totalShiftMinutes().toPlainString(), metrics.peakBacklog(),
                                result.valid() ? "通过已评估的校验。" : "校验拦截，指标仅覆盖可关联的调度条目。"),
                        candidate.evidenceUrl()));
                if (result.departmentAssessment() != null) {
                    var assessment = result.departmentAssessment();
                    findings.add(new Finding("verified", "%s 有 %d 班的部门窗口无交集，%d 条离港安排超出部门窗口。"
                            .formatted(label, assessment.conflicts().size(), assessment.violations().size()),
                            candidate.evidenceUrl()));
                    if (assessment.coverage().stream().anyMatch(item -> item.missingInput() > 0 || item.missingDeparture() > 0)) {
                        findings.add(new Finding("missing", label + "的部分部门窗口未评估。", candidate.evidenceUrl()));
                    }
                    var capacity = assessment.capacity();
                    if (capacity != null) {
                        int excess = capacity.windows().stream().mapToInt(DepartureCapacity.WindowResult::excess).sum();
                        findings.add(new Finding("verified", "%s核对 %d 班的恢复离港配额，%d 班超额。"
                                .formatted(label, capacity.assessedDepartures(), excess), candidate.evidenceUrl()));
                        if (capacity.outsideWindows() > 0 || capacity.missingDeparture() > 0) {
                            findings.add(new Finding("missing", label + "的部分恢复离港配额未评估。", candidate.evidenceUrl()));
                        }
                    }
                }
            } catch (IOException | ResponseStatusException | DataAccessException failure) {
                findings.add(new Finding("tool_error", "读取" + label + "方案版本失败。", jobUrl));
            }
        }

        if (evidence.size() == view.candidates().size() && evidence.size() >= 2) {
            var valid = evidence.stream().filter(e -> e.result().valid()).toList();
            if (valid.size() >= 2) {
                boolean network = valid.stream().allMatch(e -> e.result().metrics().networkDelayMinutes() != null);
                java.util.function.Function<CandidateEvidence, java.math.BigDecimal> cost = e -> network
                        ? e.result().metrics().networkDelayMinutes() : e.result().metrics().totalShiftMinutes();
                var best = valid.stream().map(cost).min(java.math.BigDecimal::compareTo).orElseThrow();
                String winners = valid.stream().filter(e -> cost.apply(e).compareTo(best) == 0)
                        .map(CandidateEvidence::label).collect(java.util.stream.Collectors.joining("、"));
                findings.add(new Finding("verified", "通过校验的方案中，" + winners + "的"
                        + (network ? "预计合计延误" : "总调时") + "最低（" + best + " 分钟）。人工审核仍需查看未评估约束。", baseUrl(id)));
            } else {
                findings.add(new Finding("verified", "通过校验的候选方案不足两套，无法比较。", baseUrl(id)));
            }
        }
        if (references != null) {
            for (String reference : references.stream().map(String::strip).distinct().toList()) {
                addFlightEvidence(findings, evidence, reference, view.inputUrl());
            }
        }
        String status = findings.stream().anyMatch(item -> item.status().equals("tool_error")) ? "tool_error"
                : findings.stream().anyMatch(item -> item.status().equals("missing")) ? "partial" : "complete";
        return new Summary(status, findings);
    }

    private void addFlightEvidence(List<Finding> findings, List<CandidateEvidence> evidence, String reference, String inputUrl) {
        boolean found = false;
        for (CandidateEvidence candidate : evidence) {
            for (PlanRow row : candidate.result().flights()) {
                if (!reference.equalsIgnoreCase(row.flightId()) && !reference.equalsIgnoreCase(row.flightNumber())) {
                    continue;
                }
                found = true;
                String identity = row.flightNumber() == null ? row.flightId() : row.flightNumber() + "（" + row.flightId() + "）";
                String proposed = row.proposed() == null ? "缺少离港安排" : "方案离港 " + row.proposed();
                findings.add(new Finding(row.proposed() == null ? "missing" : "verified", "%s 的 %s 原计划 %s，%s。"
                        .formatted(candidate.label(), identity, row.planned(), proposed), candidate.url()));
            }
        }
        if (!found) {
            findings.add(new Finding("missing", "已取得的方案明细无此航班证据，无法核实所请求的航班。", inputUrl));
        }
    }

    private static String baseUrl(UUID id) {
        return "/api/recovery/cases/" + id;
    }

    private record CandidateEvidence(String label, String url, Evaluation result) {}
}
