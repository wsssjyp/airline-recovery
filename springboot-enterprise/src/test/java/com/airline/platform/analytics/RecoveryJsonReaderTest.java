package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.stream.IntStream;

import static org.assertj.core.api.Assertions.*;

class RecoveryJsonReaderTest {
    record Snapshot(String name) {}

    @TempDir
    Path directory;

    @Test
    void concurrentReadsShareOneParsedVersionAndFileChangesAreObserved() throws Exception {
        Path file = directory.resolve("snapshot.json");
        Files.writeString(file, "{\"name\":\"first\"}");
        var reader = new RecoveryJsonReader(new ObjectMapper());
        var executor = Executors.newFixedThreadPool(8);
        try {
            var reads = IntStream.range(0, 16).mapToObj(index -> executor.submit(() -> reader.read(file, Snapshot.class))).toList();
            Snapshot initial = reads.get(0).get(5, TimeUnit.SECONDS);
            assertThat(initial.name()).isEqualTo("first");
            for (var read : reads) {
                assertThat(read.get(5, TimeUnit.SECONDS)).isSameAs(initial);
            }
        } finally {
            executor.shutdownNow();
        }
        Files.writeString(file, "{\"name\":\"replaced\"}");
        assertThat(reader.read(file, Snapshot.class).name()).isEqualTo("replaced");
        Files.delete(file);
        assertThatThrownBy(() -> reader.read(file, Snapshot.class)).isInstanceOf(NoSuchFileException.class);
    }
}
