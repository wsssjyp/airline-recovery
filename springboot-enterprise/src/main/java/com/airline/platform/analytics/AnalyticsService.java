package com.airline.platform.analytics;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.util.FileSystemUtils;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.locks.ReentrantLock;

import static com.airline.platform.analytics.AnalyticsJob.*;
import static com.airline.platform.analytics.AnalyticsPaths.*;

@Service
final class AnalyticsService {

    private final AnalyticsPaths paths;
    private final PythonAnalytics python;
    private final ObjectMapper json;
    private final AnalyticsRepository jobs;
    private final AnalyticsOptions options;
    private final MeterRegistry metrics;
    private final ReentrantLock uploads = new ReentrantLock();

    AnalyticsService(AnalyticsPaths paths, PythonAnalytics python, ObjectMapper json,
                     AnalyticsRepository jobs, AnalyticsOptions options, MeterRegistry metrics) {
        this.paths = paths;
        this.python = python;
        this.json = json;
        this.jobs = jobs;
        this.options = options;
        this.metrics = metrics;
    }

    record UploadResult(String message, List<String> files, UUID jobId) {}

    record Dates(List<LocalDate> date_list) {}

    record RecoveryResult(UUID batchId, UUID jobId, LocalDate date, String scheduleUrl,
                          String backlogUrl, String imageUrl) {}

    UploadResult upload(String kind, List<MultipartFile> files) throws IOException {
        if (files.isEmpty()) {
            throw new IllegalArgumentException("请上传至少一个文件");
        }
        if (!uploads.tryLock()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "正在处理另一批上传，请稍后重试");
        }
        try {
            ActiveBatch active = activeBatch();
            UUID id = UUID.randomUUID();
            Path batch = paths.batch(id);
            Path input = Files.createDirectories(batch.resolve(kind));
            String otherKind = kind.equals("flight") ? "weather" : "flight";
            Files.createDirectories(batch.resolve(otherKind));
            if (!AnalyticsPaths.BASELINE.equals(active.batch())) {
                Path previous = paths.batch(active.batch());
                copyFiles(previous.resolve(kind), input);
                copyFiles(previous.resolve(otherKind), batch.resolve(otherKind));
            }
            List<String> filenames = saveUploads(input, files);
            Path output = batch.resolve("output");
            prepare(output, batch);
            List<LocalDate> dates = dates(output);
            UUID job;
            try {
                job = jobs.activateBatch(active.recorded(), id, fingerprint("batch", id.toString()), batchSteps(dates));
            } catch (QueueFull | ActiveBatchChanged rejection) {
                try {
                    FileSystemUtils.deleteRecursively(batch);
                } catch (IOException cleanup) {
                    rejection.addSuppressed(cleanup);
                }
                throw rejection;
            }
            String message = dates.isEmpty() ? "数据处理完成，预测需要航班与天气数据日期重合" : "数据处理完成，模型任务已提交";
            return new UploadResult(message, filenames, job);
        } finally {
            uploads.unlock();
        }
    }

    Submission applyStops(LocalDateTime start, LocalDateTime end) throws IOException {
        start = start.withNano(0);
        end = end.withNano(0);
        if (!end.isAfter(start) || end.isAfter(start.toLocalDate().plusDays(1).atStartOfDay())) {
            throw new IllegalArgumentException("停航结束时间须晚于开始时间，且不能超过次日零点");
        }
        ActiveBatch active = activeBatch();
        LocalDate date = start.toLocalDate();
        if (!dates(paths.prepared(active.batch())).contains(date)) {
            throw new IllegalArgumentException("该日期没有可用的航班和天气数据");
        }
        String key = fingerprint("stops", active.batch().toString(), "ZGGG",
                start.toString(), end.toString(), options.modelVersion());
        List<Step> steps = new ArrayList<>();
        addRecovery(steps, start, end);
        Submission submission = jobs.submitStops(active.recorded(), active.batch(), key, steps);
        metrics.counter("airline.analytics.stop.submissions", "result", submission.reused() ? "reused" : "created")
                .increment();
        return submission;
    }

    Status job(UUID id) throws IOException {
        Optional<Status> current = jobs.status(id);
        if (current.isPresent()) {
            return current.get();
        }
        Path status = paths.workspace().resolve("jobs").resolve(id.toString()).resolve("status.json");
        if (!Files.isRegularFile(status)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "任务不存在");
        }
        var legacy = json.readTree(status.toFile());
        String state = legacy.path("status").asText();
        if (state.equals("queued") || state.equals("running")) {
            return new Status(id, "interrupted", "旧版任务没有保存执行参数，请重新提交", List.of());
        }
        return new Status(id, state, legacy.path("message").asText(), List.of());
    }

    QueueLoad queueLoad() {
        return jobs.queueLoad();
    }

    Path resource(String relativePath) throws IOException {
        UUID batch = activeBatch().batch();
        Optional<Artifact> result = publishedArtifact(batch, relativePath);
        if (result.isPresent()) {
            return paths.attempt(result.get()).resolve(relativePath);
        }
        Path generated = AnalyticsPaths.BASELINE.equals(batch)
                ? paths.workspace().resolve("baseline").resolve(relativePath) : paths.prepared(batch).resolve(relativePath);
        if (Files.isRegularFile(generated)) {
            return generated;
        }
        if (AnalyticsPaths.BASELINE.equals(batch)) {
            Path bundled = paths.prepared(batch).resolve(relativePath);
            if (Files.isRegularFile(bundled)) {
                return bundled;
            }
        }
        throw new ResponseStatusException(HttpStatus.NOT_FOUND, "结果尚未生成");
    }

    Optional<RecoveryResult> recoveryResult(LocalDate date) throws IOException {
        UUID batch = activeBatch().batch();
        return jobs.result(batch, recoveryKey(date)).map(artifact -> {
            String url = "/api/analytics/artifacts/" + artifact.jobId() + "/" + artifact.position() + "/" + date + "/";
            return new RecoveryResult(batch, artifact.jobId(), date,
                    url + "schedule.json", url + "backlog.json", url + "evaluation.png");
        });
    }

    Path recoveryArtifact(UUID jobId, int position, LocalDate date, String name) {
        String relative = switch (name) {
            case "schedule.json" -> SCHEDULE;
            case "backlog.json" -> backlog(date);
            case "evaluation.png" -> chart(date);
            default -> throw new ResponseStatusException(HttpStatus.NOT_FOUND, "结果不存在");
        };
        return jobs.publishedVersion(jobId, position, date)
                .map(artifact -> paths.attempt(artifact).resolve(relative))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "结果不存在"));
    }

    private Optional<Artifact> publishedArtifact(UUID batch, String path) {
        if (path.startsWith("STGMAGNet/")) {
            return jobs.result(batch, FORECAST_KEY);
        }
        if (path.equals(SCHEDULE)) {
            return jobs.latestSchedule(batch);
        }
        if (path.startsWith("backlog/") || path.startsWith("evaluation/")) {
            int start = path.indexOf('/') + 1;
            String suffix = path.startsWith("backlog/") ? "_merged_df.json" : ".png";
            LocalDate date = LocalDate.parse(path.substring(start, path.length() - suffix.length()));
            return jobs.result(batch, recoveryKey(date));
        }
        return Optional.empty();
    }

    private void prepare(Path output, Path batch) throws IOException {
        Timer.Sample sample = Timer.start(metrics);
        String outcome = "failed";
        try {
            python.run(output, "prepare", batch.toString());
            outcome = "completed";
        } finally {
            sample.stop(metrics.timer("airline.analytics.stage.duration", "stage", "prepare", "pool", "request", "outcome", outcome));
        }
    }

    private List<String> saveUploads(Path input, List<MultipartFile> files) throws IOException {
        List<String> filenames = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (MultipartFile file : files) {
            String original = file.getOriginalFilename();
            String filename = original == null ? "" : original.replace('\\', '/');
            filename = filename.substring(filename.lastIndexOf('/') + 1);
            if (file.isEmpty() || filename.matches(".*[:*?<>|\"\\p{Cntrl}].*")
                    || !filename.toLowerCase(Locale.ROOT).matches(".+\\.(csv|xls|xlsx)")) {
                throw new IllegalArgumentException("请上传有效的 CSV 或 Excel 文件");
            }
            if (!seen.add(filename.toLowerCase(Locale.ROOT))) {
                throw new IllegalArgumentException("同一批上传包含重名文件");
            }
            Path destination = input.resolve(filename);
            try (var content = file.getInputStream()) {
                Files.copy(content, destination, StandardCopyOption.REPLACE_EXISTING);
            }
            filenames.add(filename);
        }
        return filenames;
    }

    private void copyFiles(Path source, Path destination) throws IOException {
        try (var entries = Files.list(source)) {
            for (Path entry : entries.filter(Files::isRegularFile).toList()) {
                Files.copy(entry, destination.resolve(entry.getFileName()));
            }
        }
    }

    List<LocalDate> dates(Path output) throws IOException {
        return json.readValue(output.resolve("date_list.json").toFile(), Dates.class).date_list();
    }

    ActiveBatch activeBatch() throws IOException {
        UUID recorded = jobs.activeBatch();
        if (recorded != null) {
            return new ActiveBatch(recorded, recorded);
        }
        Path legacyActive = paths.workspace().resolve("active");
        UUID batch = Files.isRegularFile(legacyActive)
                ? UUID.fromString(Files.readString(legacyActive).strip()) : AnalyticsPaths.BASELINE;
        return new ActiveBatch(null, batch);
    }

    private List<Step> batchSteps(List<LocalDate> dates) {
        if (dates.isEmpty()) {
            return List.of();
        }
        List<Step> steps = new ArrayList<>();
        steps.add(new Step(Operation.forecast, null, null, null, null));
        steps.add(new Step(Operation.publish_forecast, null, null, null, 0));
        for (LocalDate date : dates) {
            addRecovery(steps, date.atTime(8, 0), date.atTime(10, 0));
        }
        return steps;
    }

    private void addRecovery(List<Step> steps, LocalDateTime start, LocalDateTime end) {
        int index = steps.size();
        LocalDate date = start.toLocalDate();
        steps.add(new Step(Operation.recover, date, start, end, null));
        steps.add(new Step(Operation.publish_recovery, date, null, null, index));
    }

    private String fingerprint(String... parts) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(String.join("\0", parts).getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    record ActiveBatch(UUID recorded, UUID batch) {}
}
