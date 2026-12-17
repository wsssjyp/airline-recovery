package com.airline.platform.analytics;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.actuate.health.Health;
import org.springframework.boot.actuate.health.HealthIndicator;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

@Component("artifactStorage")
final class ArtifactStorage implements HealthIndicator {
    private final AnalyticsPaths paths;
    private final String expectedId;

    ArtifactStorage(AnalyticsPaths paths,
                    @Value("${airline.analytics.shared-storage-id:}") String expectedId,
                    @Value("${airline.analytics.require-shared-storage:false}") boolean required,
                    @Value("${AIRLINE_DATA_ROOT:}") String dataRoot) {
        if (required && (expectedId.isBlank() || dataRoot.isBlank() || !Path.of(dataRoot).isAbsolute())) {
            throw new IllegalArgumentException("Replica storage requires AIRLINE_SHARED_STORAGE_ID and an absolute AIRLINE_DATA_ROOT");
        }
        this.paths = paths;
        this.expectedId = expectedId.strip();
    }

    boolean mounted() {
        if (expectedId.isEmpty()) {
            return true;
        }
        try {
            var workspace = paths.workspace();
            return Files.isDirectory(workspace) && Files.isReadable(workspace) && Files.isWritable(workspace)
                    && expectedId.equals(Files.readString(workspace.resolve(".airline-storage-id")).strip());
        } catch (IOException | SecurityException unavailable) {
            return false;
        }
    }

    @Override
    public Health health() {
        if (!mounted()) {
            return Health.down().build();
        }
        if (expectedId.isEmpty()) {
            return Health.up().build();
        }
        try {
            Files.delete(Files.createTempFile(paths.workspace(), ".readiness-", ".tmp"));
            return Health.up().build();
        } catch (IOException | SecurityException unavailable) {
            return Health.down().build();
        }
    }
}
