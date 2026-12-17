package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeoutException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

@Component
final class PythonAnalytics {

    private static final Logger log = LoggerFactory.getLogger(PythonAnalytics.class);
    private final AnalyticsPaths paths;
    private final ObjectMapper protocol = new ObjectMapper();
    private final ArrayDeque<Process> idle = new ArrayDeque<>();
    private final Set<Process> processes = new HashSet<>();
    private boolean closed;

    PythonAnalytics(AnalyticsPaths paths) {
        this.paths = paths;
    }

    void run(Path workingResult, String operation, String... arguments) throws IOException {
        Files.createDirectories(workingResult);
        Path scripts = paths.root().resolve("src/server");
        if (operation.equals("replay") || operation.equals("recover") || operation.equals("forecast")) {
            runRecovery(scripts, workingResult, operation, arguments);
            return;
        }
        Path logfile = workingResult.resolve(operation + ".log");
        List<String> command = new ArrayList<>(List.of(paths.python(), "-u", "analytics_worker.py", operation));
        command.addAll(List.of(arguments));
        ProcessBuilder builder = new ProcessBuilder(command)
                .directory(scripts.toFile())
                .redirectErrorStream(true)
                .redirectOutput(logfile.toFile());
        builder.environment().put("PYTHONUTF8", "1");
        builder.environment().put("MPLBACKEND", "Agg");
        Process process = builder.start();
        try {
            if (!process.waitFor(paths.timeout().toMillis(), TimeUnit.MILLISECONDS)) {
                stop(process);
                throw new IOException("Python " + operation + " timed out");
            }
            if (process.exitValue() == 2 && operation.equals("prepare")) {
                throw new IllegalArgumentException(Files.readAllLines(logfile).stream()
                        .reduce((first, last) -> last).orElse("上传的数据无法处理"));
            }
            if (process.exitValue() != 0) {
                throw new IOException("Python " + operation + " exited with code " + process.exitValue());
            }
        } catch (InterruptedException e) {
            stop(process);
            Thread.currentThread().interrupt();
            throw new IOException("Python " + operation + " was interrupted", e);
        } catch (IOException e) {
            log.error("Analytics operation {} failed. Log: {}", operation, logfile, e);
            throw e;
        }
    }

    void warmup() throws IOException {
        runRecovery(paths.root().resolve("src/server"), paths.workspace(), "warmup", new String[0]);
    }

    // The general executor bounds concurrency. Each borrowed process handles
    // one command at a time and owns its model, graph paths and Python globals.
    private synchronized Process borrow(Path scripts) throws IOException {
        if (closed) throw new IOException("Recovery workers are stopping");
        while (!idle.isEmpty()) {
            Process process = idle.removeFirst();
            if (process.isAlive()) return process;
            processes.remove(process);
        }
        ProcessBuilder builder = new ProcessBuilder(paths.python(), "-u", "analytics_worker.py", "serve-recovery")
                .directory(scripts.toFile()).redirectError(ProcessBuilder.Redirect.INHERIT);
        builder.environment().put("PYTHONUTF8", "1");
        builder.environment().put("MPLBACKEND", "Agg");
        Process process = builder.start();
        processes.add(process);
        return process;
    }

    private void runRecovery(Path scripts, Path output, String operation, String[] arguments) throws IOException {
        var command = new ArrayList<>(List.of(operation));
        command.addAll(List.of(arguments));
        String request = protocol.writeValueAsString(command);
        Process process = borrow(scripts);
        boolean success = false;
        try {
            var response = new FutureTask<Void>(() -> {
                var writer = process.outputWriter(StandardCharsets.UTF_8);
                writer.write(request);
                writer.newLine();
                writer.flush();
                var reader = process.inputReader(StandardCharsets.UTF_8);
                String line;
                while ((line = reader.readLine()) != null) {
                    if ("RECOVERY_DONE".equals(line)) return null;
                    log.debug("Python worker: {}", line);
                }
                throw new IOException("Worker exited before completion");
            });
            Thread io = new Thread(response, "recovery-worker-io");
            io.setDaemon(true);
            io.start();
            response.get(paths.timeout().toMillis(), TimeUnit.MILLISECONDS);
            success = true;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Analytics request interrupted", e);
        } catch (TimeoutException e) {
            throw new IOException("Analytics request timed out", e);
        } catch (ExecutionException e) {
            throw new IOException("Analytics request failed: " + operation + " in " + output, e.getCause());
        } finally {
            synchronized (this) {
                if (success && !closed && process.isAlive()) {
                    idle.addLast(process);
                } else {
                    processes.remove(process);
                    stop(process);
                }
            }
        }
    }

    @PreDestroy
    synchronized void close() {
        closed = true;
        processes.forEach(this::stop);
        processes.clear();
        idle.clear();
    }

    private void stop(Process process) {
        process.descendants().forEach(ProcessHandle::destroyForcibly);
        process.destroyForcibly();
    }
}
