package com.airline.platform.analytics;

import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.MediaTypeFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.math.BigDecimal;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.Principal;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Map;
import java.util.UUID;

@RestController
public class AnalyticsController {

    private static final Logger log = LoggerFactory.getLogger(AnalyticsController.class);
    private final AnalyticsService analytics;
    private final AnalyticsPaths paths;
    private final RecoveryCases recovery;
    private final RecoveryExplanation explanation;

    AnalyticsController(AnalyticsService analytics, AnalyticsPaths paths, RecoveryCases recovery,
                        RecoveryExplanation explanation) {
        this.analytics = analytics;
        this.paths = paths;
        this.recovery = recovery;
        this.explanation = explanation;
    }

    @GetMapping({"/", "/index.html"})
    ResponseEntity<Resource> index() {
        return file(paths.root().resolve("dist/index.html"), MediaType.TEXT_HTML);
    }

    @GetMapping("/assets/{name:[a-zA-Z0-9_.-]+}")
    ResponseEntity<Resource> asset(@PathVariable String name) {
        Path assets = paths.root().resolve("dist/assets");
        Path resource = assets.resolve(name).normalize();
        if (!assets.equals(resource.getParent())) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return file(resource, MediaTypeFactory.getMediaType(name).orElse(MediaType.APPLICATION_OCTET_STREAM));
    }

    @GetMapping({"/flight.json", "/weather.json", "/date_list.json", "/time_span.json",
            "/STGMAGNet/all.json", "/STGMAGNet/backlog.json", "/DQN/schedule.json"})
    ResponseEntity<Resource> data(HttpServletRequest request) throws IOException {
        String url = request.getRequestURI().substring(request.getContextPath().length() + 1);
        return file(analytics.resource(url), MediaType.APPLICATION_JSON);
    }

    @GetMapping("/backlog/{date}_merged_df.json")
    ResponseEntity<Resource> backlog(@PathVariable LocalDate date) throws IOException {
        return file(analytics.resource("backlog/" + date + "_merged_df.json"), MediaType.APPLICATION_JSON);
    }

    @GetMapping("/evaluation/{date}.png")
    ResponseEntity<Resource> chart(@PathVariable LocalDate date) throws IOException {
        return file(analytics.resource("evaluation/" + date + ".png"), MediaType.IMAGE_PNG);
    }

    @PostMapping(value = "/upload/{kind:flight|weather}", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    AnalyticsService.UploadResult upload(@PathVariable String kind,
                                         @RequestParam("files") List<MultipartFile> files) throws IOException {
        return analytics.upload(kind, files);
    }

    record StopRequest(String one, String two) {}

    record ChartRequest(LocalDate date) {}

    record ReplayRequest(LocalDateTime start, LocalDateTime end, String airport, String timezone,
                         BigDecimal minimumDepartureSpacingMinutes) {
        Integer exactSpacing() {
            try {
                return minimumDepartureSpacingMinutes == null ? null : minimumDepartureSpacingMinutes.intValueExact();
            } catch (ArithmeticException invalid) {
                throw new IllegalArgumentException("最小离港间隔须为 1 至 60 的整数分钟");
            }
        }
    }

    record ReviewRequest(UUID jobId, UUID artifactVersion, String outcome, String reviewer, String note) {}

    record ExplanationRequest(List<String> flightReferences) {}

    @GetMapping("/api/recovery/dates")
    List<LocalDate> recoveryDates() throws IOException {
        return recovery.activeDates();
    }

    @GetMapping("/api/recovery/airports")
    RecoveryAirports recoveryAirports() {
        return recovery.airports();
    }

    @GetMapping("/api/recovery/cases")
    List<RecoveryCases.Replay> recoveryCases() {
        return recovery.list();
    }

    @PostMapping("/api/recovery/cases")
    ResponseEntity<RecoveryCases.Replay> createRecoveryCase(@RequestBody ReplayRequest request) throws IOException {
        var replay = recovery.create(request.start(), request.end(), request.airport(), request.timezone(),
                request.exactSpacing());
        return ResponseEntity.created(URI.create("/api/recovery/cases/" + replay.id())).body(replay);
    }

    @PostMapping("/api/recovery/cases/{id}/replay")
    ResponseEntity<RecoveryCases.Replay> repeatRecoveryCase(@PathVariable UUID id) throws IOException {
        var replay = recovery.repeat(id);
        return ResponseEntity.created(URI.create("/api/recovery/cases/" + replay.id())).body(replay);
    }

    @PostMapping("/api/recovery/cases/{id}/department-replay")
    ResponseEntity<RecoveryCases.Replay> departmentReplay(@PathVariable UUID id,
            @RequestBody DepartmentConstraints.Inputs inputs) throws IOException {
        var replay = recovery.repeatWithDepartments(id, inputs);
        return ResponseEntity.created(URI.create("/api/recovery/cases/" + replay.id())).body(replay);
    }

    @GetMapping("/api/recovery/cases/{id}/department-inputs")
    DepartmentConstraints.Inputs recoveryDepartmentInputs(@PathVariable UUID id) throws IOException {
        return recovery.departmentInputs(id);
    }

    @GetMapping("/api/recovery/cases/{id}")
    RecoveryCases.View recoveryCase(@PathVariable UUID id) throws IOException {
        return recovery.view(id);
    }

    @GetMapping("/api/recovery/cases/{id}/input")
    RecoveryEvaluation.Input recoveryInput(@PathVariable UUID id) throws IOException {
        return recovery.input(id);
    }

    @GetMapping("/api/recovery/cases/{id}/flight-bindings")
    List<RecoveryCases.Binding> flightBindings(@PathVariable UUID id) {
        return recovery.bindings(id);
    }

    @PostMapping("/api/recovery/cases/{id}/application")
    RecoveryFlightClient.Receipt applyRecovery(@PathVariable UUID id, Principal principal) throws IOException {
        return recovery.apply(id, principal.getName());
    }

    @GetMapping("/api/recovery/cases/{id}/application-request")
    RecoveryCases.ApplicationRequest recoveryApplicationRequest(@PathVariable UUID id) {
        return recovery.applicationRequest(id);
    }

    @GetMapping("/api/recovery/cases/{id}/application")
    RecoveryFlightClient.Receipt recoveryApplication(@PathVariable UUID id) {
        return recovery.application(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "案例尚未应用到演练航班"));
    }

    @GetMapping("/api/recovery/cases/{id}/plans/{job}/{version}")
    RecoveryEvaluation.Evaluation recoveryPlan(@PathVariable UUID id, @PathVariable UUID job,
                                                @PathVariable UUID version) throws IOException {
        return recovery.evaluation(id, job, version);
    }

    @PostMapping("/api/recovery/cases/{id}/reviews")
    RecoveryCases.Review reviewRecovery(@PathVariable UUID id, @RequestBody ReviewRequest request,
                                         Principal principal) throws IOException {
        String reviewer = principal == null ? request.reviewer() : principal.getName();
        return recovery.review(id, request.jobId(), request.artifactVersion(), request.outcome(), reviewer, request.note());
    }

    @PostMapping("/api/recovery/cases/{id}/explanation")
    RecoveryExplanation.Summary explainRecovery(@PathVariable UUID id,
                                                 @RequestBody(required = false) ExplanationRequest request) {
        return explanation.explain(id, request == null ? null : request.flightReferences());
    }

    @PostMapping("/api/apply-stops")
    ResponseEntity<Map<String, Object>> applyStops(@RequestBody StopRequest request) throws IOException {
        return queueStops(request.one(), request.two());
    }

    @PostMapping("/apply_stops_form")
    ResponseEntity<Map<String, Object>> applyStopsForm(@RequestParam String one,
                                                       @RequestParam String two) throws IOException {
        return queueStops(one, two);
    }

    @GetMapping("/api/analytics/jobs/{id}")
    AnalyticsJob.Status job(@PathVariable UUID id) throws IOException {
        return analytics.job(id);
    }

    @GetMapping("/api/analytics/queue")
    AnalyticsJob.QueueLoad queueLoad() {
        return analytics.queueLoad();
    }

    @GetMapping("/api/analytics/results/{date}")
    AnalyticsService.RecoveryResult recoveryResult(@PathVariable LocalDate date) throws IOException {
        return analytics.recoveryResult(date)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "结果尚未发布"));
    }

    @GetMapping("/api/analytics/artifacts/{jobId}/{position}/{date}/{name}")
    ResponseEntity<Resource> recoveryArtifact(@PathVariable UUID jobId, @PathVariable int position,
                                              @PathVariable LocalDate date, @PathVariable String name) {
        return file(analytics.recoveryArtifact(jobId, position, date, name),
                name.equals("evaluation.png") ? MediaType.IMAGE_PNG : MediaType.APPLICATION_JSON);
    }

    @PostMapping("/api/generate-evaluation-chart")
    Map<String, String> chartLink(@RequestBody ChartRequest request) throws IOException {
        if (request.date() == null) {
            throw new IllegalArgumentException("请选择评估日期");
        }
        var result = analytics.recoveryResult(request.date());
        if (result.isPresent()) {
            return Map.of("imageUrl", result.get().imageUrl());
        }
        String legacyPath = "evaluation/" + request.date() + ".png";
        analytics.resource(legacyPath);
        return Map.of("imageUrl", "/" + legacyPath);
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<Map<String, String>> requestError(ResponseStatusException failure) {
        String message = failure.getReason() == null ? "找不到请求的资源" : failure.getReason();
        return error(failure.getStatusCode().value(), message);
    }

    @ExceptionHandler({IllegalArgumentException.class, DateTimeParseException.class})
    ResponseEntity<Map<String, String>> invalidInput(RuntimeException failure) {
        String message = failure instanceof DateTimeParseException ? "停航时间格式无效" : failure.getMessage();
        return error(400, message);
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<Map<String, String>> uploadTooLarge() {
        return error(413, "上传文件超过大小限制");
    }

    @ExceptionHandler(AnalyticsJob.ActiveBatchChanged.class)
    ResponseEntity<Map<String, String>> changedBatch() {
        return error(409, "数据批次已更新，请重新提交");
    }

    @ExceptionHandler(AnalyticsJob.QueueFull.class)
    ResponseEntity<Map<String, Object>> queueFull(AnalyticsJob.QueueFull failure) {
        String message = failure.oversized() ? "提交的批次超出任务队列容量，请缩小批次"
                : "后台任务队列已满，请稍后重试";
        var response = ResponseEntity.status(failure.oversized() ? HttpStatus.UNPROCESSABLE_ENTITY : HttpStatus.TOO_MANY_REQUESTS);
        if (!failure.oversized()) {
            response.header(HttpHeaders.RETRY_AFTER, "5");
        }
        return response.body(Map.of("code", failure.oversized() ? "analytics_batch_too_large" : "analytics_queue_full",
                "error", message, "message", message, "pendingSteps", failure.load.pendingSteps(),
                "maxPendingSteps", failure.load.maxPendingSteps(), "requiredSteps", failure.requiredSteps));
    }

    @ExceptionHandler({HttpMessageNotReadableException.class, MissingServletRequestParameterException.class,
            MissingServletRequestPartException.class, MethodArgumentTypeMismatchException.class})
    ResponseEntity<Map<String, String>> invalidRequest() {
        return error(400, "请检查请求字段和格式");
    }

    @ExceptionHandler(IOException.class)
    ResponseEntity<Map<String, String>> processingFailed(IOException failure) {
        log.error("Analytics request failed", failure);
        return error(500, "数据处理失败，请查看服务日志");
    }

    private ResponseEntity<Map<String, Object>> queueStops(String one, String two) throws IOException {
        AnalyticsJob.Submission submission = analytics.applyStops(parseTime(one), parseTime(two));
        return ResponseEntity.accepted()
                .location(URI.create("/api/analytics/jobs/" + submission.id()))
                .body(Map.of("status", "ok", "jobId", submission.id(), "one", one, "two", two,
                        "reused", submission.reused(), "message",
                        submission.reused() ? "已找到相同的停航重算任务" : "停航重算任务已提交"));
    }

    private LocalDateTime parseTime(String value) {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException("请提供停航的开始和结束时间");
        }
        String time = value.replace(' ', 'T');
        if (time.endsWith("T24:00:00")) {
            return LocalDate.parse(time.substring(0, time.indexOf('T'))).plusDays(1).atStartOfDay();
        }
        return LocalDateTime.parse(time);
    }

    private ResponseEntity<Map<String, String>> error(int status, String message) {
        return ResponseEntity.status(status).body(Map.of("error", message, "message", message));
    }

    private ResponseEntity<Resource> file(Path path, MediaType type) {
        if (!Files.isRegularFile(path)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return ResponseEntity.ok().contentType(type).cacheControl(CacheControl.noStore())
                .body(new FileSystemResource(path));
    }
}
