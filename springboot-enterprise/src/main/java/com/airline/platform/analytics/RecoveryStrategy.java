package com.airline.platform.analytics;

import java.util.List;

import static com.airline.platform.analytics.AnalyticsJob.WorkerPool;

/** Stable keys shared by replay snapshots, the workbench and bounded metric labels. */
enum RecoveryStrategy {
    dqn("DQN", WorkerPool.general),
    fifo("FIFO", WorkerPool.baseline),
    edd("最早轮转期限", WorkerPool.baseline),
    max_propagation("最大传播损失", WorkerPool.baseline),
    marginal("边际传播优先", WorkerPool.baseline);

    static final List<RecoveryStrategy> ALL = List.of(values());
    static final List<RecoveryStrategy> LEGACY = List.of(dqn, fifo);
    final String label;
    final WorkerPool pool;

    RecoveryStrategy(String label, WorkerPool pool) {
        this.label = label;
        this.pool = pool;
    }

    String version(String model, String baseline) {
        return switch (this) {
            case dqn -> model;
            case fifo -> baseline;
            default -> name() + "-rotation-v1";
        };
    }
}
