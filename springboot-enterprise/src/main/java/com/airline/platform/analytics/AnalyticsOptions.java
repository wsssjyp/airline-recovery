package com.airline.platform.analytics;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.time.Duration;

@ConfigurationProperties("airline.analytics")
public record AnalyticsOptions(int workers, int baselineWorkers, Duration reconciliationInterval, Duration lease, Duration retryDelay,
                               int maxAttempts, String modelVersion, int maxPendingSteps) {

    boolean supportsReplay(String version) {
        // Replays use the checkpoint frozen in their snapshot, including the old SB3 format.
        if ("stgmagnet-result8+fair-dqn-v4".equals(modelVersion)
                && "stgmagnet-result8+rotation-dqn-v3".equals(version)) return true;
        return modelVersion.equals(version) || (("stgmagnet-result8+fair-dqn-v4".equals(modelVersion)
                || "stgmagnet-result8+rotation-dqn-v3".equals(modelVersion)
                || "stgmagnet-result8+forecast-dqn-v2".equals(modelVersion))
                && ("stgmagnet-result8+forecast-dqn-v2".equals(version)
                || "stgmagnet-result8+dqn-99".equals(version)
                || "stgmagnet-result8+candidate-dqn-v1".equals(version)));
    }

    public AnalyticsOptions {
        if (workers < 0 || baselineWorkers < 0 || maxAttempts < 1 || maxPendingSteps < 1 || lease.toMillis() < 300
                || reconciliationInterval.toMillis() < 1 || retryDelay.isNegative()
                || modelVersion.isBlank() || modelVersion.length() > 128) {
            throw new IllegalArgumentException("Invalid airline analytics worker settings");
        }
    }
}
