package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.nio.file.attribute.FileTime;

final class RecoveryJsonReader {
    private static final int MAX_FILE_BYTES = 512 * 1024;
    private static final int CACHE_WEIGHT = 8 * 1024 * 1024;

    private final ObjectMapper json;
    private final Cache<FileVersion, Object> entries = Caffeine.newBuilder()
            .maximumWeight(CACHE_WEIGHT)
            .weigher((FileVersion key, Object value) -> Math.max(1024, (int) key.size()))
            .build();

    RecoveryJsonReader(ObjectMapper json) {
        this.json = json;
    }

    <T> T read(Path path, Class<T> type) throws IOException {
        // Published JSON and case snapshots are immutable. A fresh stat keeps deletion and replacement visible.
        BasicFileAttributes attributes = Files.readAttributes(path, BasicFileAttributes.class);
        if (attributes.size() > MAX_FILE_BYTES) {
            return json.readValue(path.toFile(), type);
        }
        var version = new FileVersion(path, type, attributes.size(), attributes.lastModifiedTime(), attributes.fileKey());
        try {
            return type.cast(entries.get(version, key -> {
                try {
                    return json.readValue(key.path().toFile(), type);
                } catch (IOException failure) {
                    throw new UncheckedIOException(failure);
                }
            }));
        } catch (UncheckedIOException failure) {
            throw failure.getCause();
        }
    }

    private record FileVersion(Path path, Class<?> type, long size, FileTime modifiedAt, Object fileKey) {}
}
