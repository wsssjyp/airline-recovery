package com.airline.platform.analytics;

import java.time.Duration;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

final class AnalyticsJob {

    enum Operation {
        forecast, recover, publish_forecast, publish_recovery
    }

    enum WorkerPool {
        general, baseline
    }

    record Step(Operation operation, LocalDate date, LocalDateTime start, LocalDateTime end, Integer prerequisite) {}

    record Submission(UUID id, boolean reused) {}

    record ReplayJobs(java.util.Map<RecoveryStrategy, UUID> jobs) {
        UUID dqn() { return jobs.get(RecoveryStrategy.dqn); }
        UUID baseline() { return jobs.get(RecoveryStrategy.fifo); }
    }

    record QueueLoad(long pendingSteps, int maxPendingSteps) {}
    record Lease(UUID jobId, UUID batchId, long order, String modelVersion, int position, Step step, WorkerPool pool,
                 int attempts, UUID token, Duration queueWait, RecoveryStrategy strategy) {}

    record Artifact(UUID jobId, int position, UUID token) {}

    record Publication(String key, Artifact artifact) {}

    record StepStatus(int position, Operation operation, LocalDate date, String status, int attempts, String errorCode) {}

    record Status(UUID jobId, String status, String message, List<StepStatus> steps) {}

    static String statusMessage(String status) {
        return switch (status) {
            case "running" -> "正在计算";
            case "queued" -> "等待执行或重试";
            case "failed" -> "部分阶段执行失败，请查看阶段状态和任务日志";
            case "completed" -> "计算完成";
            default -> throw new IllegalArgumentException("Invalid analytics job status: " + status);
        };
    }

    static final class ActiveBatchChanged extends RuntimeException {}

    static final class QueueFull extends RuntimeException {
        final QueueLoad load;
        final int requiredSteps;

        QueueFull(QueueLoad load, int requiredSteps) {
            this.load = load;
            this.requiredSteps = requiredSteps;
        }

        boolean oversized() {
            return requiredSteps > load.maxPendingSteps();
        }
    }

    private AnalyticsJob() {}
}
