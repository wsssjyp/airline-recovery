package com.airline.platform.analytics;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.AccessDeniedException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.DosFileAttributeView;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.HexFormat;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import static com.airline.platform.analytics.RecoveryEvaluation.*;

@Service
final class RecoveryCases {
    private static final DateTimeFormatter MODEL_TIME = DateTimeFormatter.ofPattern("uuuu-MM-dd HH:mm:ss");

    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final AnalyticsService analytics;
    private final AnalyticsRepository jobs;
    private final AnalyticsPaths paths;
    private final AnalyticsOptions options;
    private final ObjectMapper json;
    private final RecoveryJsonReader snapshots;
    private final PythonAnalytics python;
    private final RecoveryFlightClient flights;
    private final RecoveryAirports airports;

    RecoveryCases(JdbcTemplate jdbc, PlatformTransactionManager manager, AnalyticsService analytics,
                  AnalyticsRepository jobs, AnalyticsPaths paths, AnalyticsOptions options, ObjectMapper json,
                  PythonAnalytics python, RecoveryFlightClient flights, RecoveryAirports airports) {
        this.jdbc = jdbc;
        this.transactions = new TransactionTemplate(manager);
        this.analytics = analytics;
        this.jobs = jobs;
        this.paths = paths;
        this.options = options;
        this.json = json;
        this.snapshots = new RecoveryJsonReader(json);
        this.python = python;
        this.flights = flights;
        this.airports = airports;
    }

    record Replay(UUID id, UUID batchId, String airport, String timezone, LocalDateTime start, LocalDateTime end,
                  String flightSha256, String weatherSha256, String airportSha256, String modelSha256,
                  UUID dqnJob, UUID fifoJob, UUID sourceCaseId, OffsetDateTime createdAt, String departmentSha256,
                  Integer minimumDepartureSpacingMinutes) {}
    private record Scenario(String airport, String timezone, Integer spacing) {}
    record Review(UUID id, UUID jobId, UUID artifactVersion, String outcome, String reviewer, String note,
                  OffsetDateTime reviewedAt) {}
    record Candidate(String method, UUID jobId, String status, String statusMessage, String version,
                     UUID artifactVersion, String evidenceUrl) {}
    record View(Replay replay, int affected, Integer pendingAtStart, int weatherSlots, int weatherReports, String inputUrl,
                List<Candidate> candidates, List<Review> reviews) {}
    record Binding(String recordId, UUID flightId, long version) {}
    record ApplicationRequest(UUID caseId, UUID artifactVersion, String requestedBy, OffsetDateTime requestedAt) {}

    List<Replay> list() {
        return jdbc.query("SELECT * FROM recovery_case ORDER BY created_at DESC, id LIMIT 50", this::replay);
    }

    List<LocalDate> activeDates() throws IOException {
        return analytics.dates(paths.prepared(analytics.activeBatch().batch()));
    }

    RecoveryAirports airports() {
        return airports;
    }

    Replay create(LocalDateTime start, LocalDateTime end, String airportCode, String timezone, Integer spacing)
            throws IOException {
        var airport = airports.resolve(airportCode, timezone);
        if (spacing != null && (spacing < 1 || spacing > 60)) {
            throw new IllegalArgumentException("最小离港间隔须为 1 至 60 分钟");
        }
        if (start == null || end == null || start.getNano() != 0 || end.getNano() != 0 || !end.isAfter(start)
                || end.isAfter(start.toLocalDate().plusDays(1).atStartOfDay())) {
            throw new IllegalArgumentException("请选择有效的停航时间，结束时间须晚于开始时间且不超过次日零点");
        }
        var rules = ZoneId.of(airport.timezone()).getRules();
        if (rules.getValidOffsets(start).size() != 1 || rules.getValidOffsets(end).size() != 1) {
            throw new IllegalArgumentException("停航起止时间在机场时区必须有唯一的 UTC 偏移");
        }
        var scenario = new Scenario(airport.code(), airport.timezone(), spacing);
        UUID batch = analytics.activeBatch().batch();
        Path prepared = paths.prepared(batch);
        if (!analytics.dates(prepared).contains(start.toLocalDate())) {
            throw new IllegalArgumentException("该日期没有共同覆盖的航班和天气数据");
        }
        jobs.requireCapacity(RecoveryStrategy.ALL.size());
        UUID id = UUID.randomUUID();
        Path snapshot = paths.replay(id);
        Path module = paths.root().resolve("src/server/DQNGNNFlightRecovery");
        Path raw = module.resolve("Data/raw");
        Path source = AnalyticsPaths.BASELINE.equals(batch) ? raw.resolve("航班运行数据.xlsx") : prepared.resolve("flight_full.csv");
        Files.createDirectories(snapshot);
        try {
            Files.copy(prepared.resolve("weather.csv"), snapshot.resolve("weather.csv"));
            Files.copy(raw.resolve("airports.csv"), snapshot.resolve("airports.csv"));
            Files.copy(module.resolve("results/models/fair_dqn_v4.zip"), snapshot.resolve("model.zip"));
            python.run(snapshot, "snapshot", source.toString(), snapshot.toString(), start.toLocalDate().toString(),
                    scenario.airport(), start.toString(), end.toString());
            Input input = readInput(id);
            var affected = affected(input, start, end);
            if (affected.isEmpty()) {
                throw new IllegalArgumentException("该运行日没有符合本次恢复条件的 " + scenario.airport() + " 航班");
            }
            String flights = sha256(snapshot.resolve("flight_full.csv"));
            String weather = sha256(snapshot.resolve("weather.csv"));
            String airports = sha256(snapshot.resolve("airports.csv"));
            String model = sha256(snapshot.resolve("model.zip"));
            return register(id, batch, scenario, start, end, flights, weather, airports, model, null,
                    options.modelVersion(), null, input.rotations() == null ? RecoveryStrategy.LEGACY : RecoveryStrategy.ALL,
                    bindFlights(scenario, flights, affected));
        } catch (IOException | RuntimeException failure) {
            discardSnapshot(snapshot, failure);
            throw failure;
        }
    }

    Replay repeat(UUID sourceId) throws IOException {
        return repeat(requireCase(sourceId, false), null);
    }

    Replay repeatWithDepartments(UUID sourceId, DepartmentConstraints.Inputs departments) throws IOException {
        Replay source = requireCase(sourceId, false);
        DepartmentConstraints.validate(departments, source, affected(readInput(sourceId), source.start(), source.end()));
        return repeat(source, departments);
    }

    private Replay repeat(Replay source, DepartmentConstraints.Inputs departments) throws IOException {
        String modelVersion = jobs.generatorVersion(source.dqnJob());
        if (!options.supportsReplay(modelVersion)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "当前环境的生成器版本与原案例不同");
        }
        var strategies = jobs.replayStates(source.id()).stream().map(AnalyticsRepository.ReplayState::method).toList();
        jobs.requireCapacity(strategies.size());
        UUID id = UUID.randomUUID();
        Path snapshot = Files.createDirectories(paths.replay(id));
        try {
            Path original = paths.replay(source.id());
            for (String name : List.of("flight_full.csv", "weather.csv", "airports.csv", "model.zip", "departures.json")) {
                Files.copy(original.resolve(name), snapshot.resolve(name));
            }
            if (Files.isRegularFile(original.resolve("outlook.npz"))) {
                Files.copy(original.resolve("outlook.npz"), snapshot.resolve("outlook.npz"));
            }
            Path resourceInput = snapshot.resolve(DepartmentConstraints.FILE);
            String departmentHash = source.departmentSha256();
            if (departments != null) {
                json.writeValue(resourceInput.toFile(), departments);
                departmentHash = sha256(resourceInput);
            } else if (departmentHash != null) {
                Files.copy(original.resolve(DepartmentConstraints.FILE), resourceInput);
                verifyDigest(resourceInput, departmentHash);
            }
            var scenario = new Scenario(source.airport(), source.timezone(), source.minimumDepartureSpacingMinutes());
            return register(id, source.batchId(), scenario, source.start(), source.end(), source.flightSha256(), source.weatherSha256(),
                    source.airportSha256(), source.modelSha256(), source.id(), modelVersion, departmentHash, strategies,
                    bindFlights(scenario, source.flightSha256(), affected(readInput(id), source.start(), source.end())));
        } catch (IOException | RuntimeException failure) {
            discardSnapshot(snapshot, failure);
            throw failure;
        }
    }

    private Replay register(UUID id, UUID batch, Scenario scenario, LocalDateTime start, LocalDateTime end,
                            String flights, String weather,
                            String airports, String model, UUID sourceId, String modelVersion, String departmentHash,
                            List<RecoveryStrategy> strategies, List<Binding> bindings) {
        return transactions.execute(tx -> {
            var candidates = jobs.submitReplay(id, batch, start, end, modelVersion,
                    (modelVersion.endsWith("+rotation-dqn-v3") || modelVersion.endsWith("+fair-dqn-v4")) ? "fifo-rotation-v4" :
                    Files.isRegularFile(paths.replay(id).resolve("outlook.npz")) ? "fifo-capacity-v3" :
                    scenario.spacing() == null ? FIFO_VERSION : FIFO_SPACING_VERSION, strategies);
            jdbc.update("""
                    INSERT INTO recovery_case(id, batch_id, airport, zone_id, closure_start, closure_end,
                        flight_hash, weather_hash, airport_hash, model_hash, dqn_job, fifo_job, source_case_id,
                        department_input_hash, minimum_departure_spacing_minutes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, id, batch, scenario.airport(), scenario.timezone(), start, end, flights, weather, airports, model,
                    candidates.dqn(), candidates.baseline(), sourceId, departmentHash, scenario.spacing());
            for (int i = 0; i < strategies.size(); i++) {
                var method = strategies.get(i);
                jdbc.update("INSERT INTO recovery_candidate(case_id, method, job_id, ordinal_no) VALUES (?, ?, ?, ?)",
                        id, method.name(), candidates.jobs().get(method), i);
            }
            if (!bindings.isEmpty()) {
                jdbc.batchUpdate("""
                        INSERT INTO recovery_case_flight(case_id, record_id, flight_id, flight_version) VALUES (?, ?, ?, ?)
                        """, bindings.stream().map(binding ->
                        new Object[]{id, binding.recordId(), binding.flightId(), binding.version()}).toList());
            }
            return requireCase(id, false);
        });
    }

    private List<Binding> bindFlights(Scenario scenario, String hash, List<Flight> affected) {
        if (!flights.enabled()) {
            return List.of();
        }
        if (affected.isEmpty() || affected.size() > 1000) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "演练案例须包含 1 至 1000 个受影响航班");
        }
        var matches = new HashMap<String, RecoveryFlightClient.Flight>();
        for (var match : flights.lookup(hash, affected.stream().map(Flight::id).toList())) {
            matches.put(match.recordId(), match.flight());
        }
        var ids = new HashSet<UUID>();
        ZoneId zone = ZoneId.of(scenario.timezone());
        return affected.stream().map(flight -> {
            var owned = matches.get(flight.id());
            if (owned == null || owned.id() == null || owned.version() == null || owned.version() < 0
                    || !scenario.airport().equals(owned.departureAirport()) || !Objects.equals(owned.flightNumber(), flight.number())
                    || !Objects.equals(owned.arrivalAirport(), flight.destination()) || owned.scheduledDeparture() == null
                    || !owned.scheduledDeparture().toInstant().equals(flight.planned().atZone(zone).toInstant())
                    || !ids.add(owned.id())) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "航班服务记录缺失或与回放不符，请核对导入数据 " + flight.id());
            }
            return new Binding(flight.id(), owned.id(), owned.version());
        }).toList();
    }

    List<Binding> bindings(UUID caseId) {
        requireCase(caseId, false);
        return jdbc.query("""
                SELECT record_id, flight_id, flight_version FROM recovery_case_flight WHERE case_id = ? ORDER BY record_id
                """, (row, index) -> new Binding(row.getString("record_id"), row.getObject("flight_id", UUID.class),
                row.getLong("flight_version")), caseId);
    }

    Optional<RecoveryFlightClient.Receipt> application(UUID caseId) {
        requireCase(caseId, false);
        return jdbc.query("SELECT * FROM recovery_case_application WHERE case_id = ?", (row, index) ->
                new RecoveryFlightClient.Receipt(caseId, row.getObject("artifact_version", UUID.class),
                        row.getInt("applied_flights"), row.getObject("applied_at", OffsetDateTime.class)), caseId)
                .stream().findFirst();
    }

    ApplicationRequest applicationRequest(UUID caseId) {
        requireCase(caseId, false);
        return jdbc.query("SELECT * FROM recovery_application_request WHERE case_id = ?", (row, index) ->
                new ApplicationRequest(caseId, row.getObject("artifact_version", UUID.class), row.getString("requested_by"),
                        row.getObject("requested_at", OffsetDateTime.class)), caseId)
                .stream().findFirst().orElseThrow(() -> missing("案例尚未提交应用请求"));
    }

    RecoveryFlightClient.Receipt apply(UUID caseId, String actor) throws IOException {
        var existing = application(caseId);
        if (existing.isPresent()) {
            return existing.get();
        }
        Replay replay = requireCase(caseId, false);
        Review confirmed = reviews(caseId).stream().filter(review -> review.outcome().equals("confirmed"))
                .findFirst().orElseThrow(() -> new ResponseStatusException(HttpStatus.CONFLICT, "请先确认一套通过校验的候选方案"));
        var bindings = new HashMap<String, Binding>();
        bindings(caseId).forEach(binding -> bindings.put(binding.recordId(), binding));
        Evaluation evidence = evaluation(caseId, confirmed.jobId(), confirmed.artifactVersion());
        if (!evidence.valid() || bindings.isEmpty() || bindings.size() != evidence.flights().size()
                || evidence.flights().stream().map(PlanRow::flightId).distinct().count() != bindings.size()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "确认方案与航班快照不匹配，请重跑案例并重新审核");
        }
        List<RecoveryFlightClient.Change> changes = evidence.flights().stream().map(row -> {
            Binding linked = bindings.get(row.flightId());
            if (linked == null || row.proposed() == null || row.proposed().isBefore(replay.end())) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "确认方案包含无法应用的航班安排");
            }
            return new RecoveryFlightClient.Change(linked.flightId(), linked.version(),
                    row.proposed().atZone(ZoneId.of(replay.timezone())).toOffsetDateTime());
        }).toList();
        jdbc.update("""
                INSERT INTO recovery_application_request(case_id, artifact_version, requested_by)
                VALUES (?, ?, ?) ON CONFLICT DO NOTHING
                """, caseId, confirmed.artifactVersion(), actor);
        var receipt = flights.apply(new RecoveryFlightClient.Command(caseId, confirmed.artifactVersion(), changes));
        // The flight service commits first. A retry after a lost response returns the same receipt.
        jdbc.update("""
                INSERT INTO recovery_case_application(case_id, artifact_version, applied_flights, applied_at)
                VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING
                """, caseId, receipt.artifactVersion(), receipt.appliedFlights(), receipt.appliedAt());
        return receipt;
    }

    private static void discardSnapshot(Path snapshot, Exception failure) {
        try {
            try (var files = Files.newDirectoryStream(snapshot)) {
                for (Path file : files) {
                    try {
                        Files.deleteIfExists(file);
                    } catch (AccessDeniedException denied) {
                        // Windows can copy the read-only flag from the model checkpoint.
                        var attributes = Files.getFileAttributeView(file, DosFileAttributeView.class, LinkOption.NOFOLLOW_LINKS);
                        if (attributes == null || !attributes.readAttributes().isReadOnly()) {
                            throw denied;
                        }
                        attributes.setReadOnly(false);
                        Files.deleteIfExists(file);
                    }
                }
            }
            Files.deleteIfExists(snapshot);
        } catch (IOException cleanup) {
            failure.addSuppressed(cleanup);
        }
    }

    Optional<Replay> byJob(UUID jobId) {
        return jdbc.query("SELECT c.* FROM recovery_case c JOIN recovery_candidate r ON r.case_id=c.id WHERE r.job_id=?", this::replay, jobId)
                .stream().findFirst();
    }

    Evaluation generate(Replay replay, AnalyticsJob.Lease lease) throws IOException {
        UUID job = lease.jobId();
        Path snapshot = paths.replay(replay.id());
        Path output = paths.attempt(new AnalyticsJob.Artifact(job, lease.position(), lease.token()));
        Files.createDirectories(output);
        long startTime = System.nanoTime();
        verifyDigest(snapshot.resolve("flight_full.csv"), replay.flightSha256());
        verifyDigest(snapshot.resolve("weather.csv"), replay.weatherSha256());
        Input input = readInput(replay.id());
        var departments = replay.departmentSha256() == null ? null : readDepartments(replay);
        List<ScheduleEntry> schedule;
        var outsideGraph = new HashSet<String>();
        var method = requireJob(replay, job);
        if (method != RecoveryStrategy.dqn) {
            schedule = input.rotations() != null
                    ? rotationPlan(input, replay.start(), replay.end(), replay.minimumDepartureSpacingMinutes(), departments, method)
                    : fifo(affected(input, replay.start(), replay.end()), replay.end(),
                    replay.minimumDepartureSpacingMinutes(), input.dynamicCapacity());
        } else {
            verifyDigest(snapshot.resolve("model.zip"), replay.modelSha256());
            verifyDigest(snapshot.resolve("airports.csv"), replay.airportSha256());
            var rules = new HashMap<String, Object>();
            rules.put("spacing", replay.minimumDepartureSpacingMinutes() == null ? 1 : replay.minimumDepartureSpacingMinutes());
            if (departments != null) rules.put("departments", departments);
            json.writeValue(output.resolve("dispatch.json").toFile(), rules);
            python.run(output, "replay", snapshot.toString(), output.toString(), replay.start().format(MODEL_TIME),
                    replay.end().format(MODEL_TIME), replay.airport());
            Path timings = output.resolve("DQN/timings.json");
            if (Files.isRegularFile(timings)) {
                json.readTree(timings.toFile()).path("outside_graph").forEach(id -> outsideGraph.add(id.asText()));
            }
            // The raw model also emits its internal action field. Keep only the evidence used by the evaluator.
            schedule = json.readerFor(new TypeReference<List<ScheduleEntry>>() {})
                    .without(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                    .readValue(output.resolve(AnalyticsPaths.SCHEDULE).toFile());
        }
        long elapsed = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startTime);
        Evaluation evaluation = evaluate(input, replay.start(), replay.end(), schedule, elapsed,
                replay.minimumDepartureSpacingMinutes(), outsideGraph);
        if (departments != null) evaluation = DepartmentConstraints.apply(departments, evaluation);
        json.writeValue(output.resolve(RESULT_FILE).toFile(), evaluation);
        return evaluation;
    }

    View view(UUID id) throws IOException {
        Replay replay = requireCase(id, false);
        Input input = readInput(id);
        var states = jobs.replayStates(id);
        var cohort = affected(input, replay.start(), replay.end());
        Integer pending = input.flights().stream().anyMatch(f -> f.cohort() == null) ? null
                : (int) cohort.stream().filter(f -> "pending".equals(f.cohort())).count();
        return new View(replay, cohort.size(), pending, input.weatherSlots(),
                input.weatherReports(), baseUrl(id) + "/input", states.stream()
                        .map(state -> candidate(id, state.method().name(), state)).toList(), reviews(id));
    }

    Input input(UUID id) throws IOException {
        requireCase(id, false);
        return readInput(id);
    }

    DepartmentConstraints.Inputs departmentInputs(UUID id) throws IOException {
        Replay replay = requireCase(id, false);
        if (replay.departmentSha256() == null) throw missing("案例未提供部门窗口数据");
        return readDepartments(replay);
    }

    Evaluation evaluation(UUID id, UUID job, UUID version) throws IOException {
        requireJob(requireCase(id, false), job);
        var result = artifact(job);
        if (!result.artifact().token().equals(version)) {
            throw missing("候选方案版本不存在");
        }
        return readEvaluation(result.artifact());
    }

    Review review(UUID caseId, UUID job, UUID version, String outcome, String reviewer, String note) throws IOException {
        if (job == null || version == null || !("confirmed".equals(outcome) || "rejected".equals(outcome))
                || reviewer == null || reviewer.isBlank() || reviewer.length() > 100 || note == null || note.isBlank()
                || note.length() > 2000) {
            throw new IllegalArgumentException("请选择方案及审核结论，并填写审核人和意见（意见最多 2000 字）");
        }
        Evaluation evaluation = evaluation(caseId, job, version);
        if (outcome.equals("confirmed") && !evaluation.valid()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "方案校验未通过，不能确认");
        }
        return transactions.execute(tx -> {
            requireCase(caseId, true);
            List<Review> previous = reviews(caseId);
            if (previous.stream().anyMatch(review -> review.outcome().equals("confirmed"))) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "该案例已经确认归档");
            }
            UUID reviewId = UUID.randomUUID();
            jdbc.update("""
                    INSERT INTO recovery_review(id, case_id, job_id, artifact_version, outcome, reviewer, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, reviewId, caseId, job, version, outcome, reviewer.strip(), note.strip());
            return jdbc.queryForObject("SELECT * FROM recovery_review WHERE id = ?", this::review, reviewId);
        });
    }

    private Candidate candidate(UUID id, String method, AnalyticsRepository.ReplayState state) {
        if (state == null) {
            throw missing("候选方案任务不存在");
        }
        String message = AnalyticsJob.statusMessage(state.status());
        if (!state.status().equals("completed") || state.artifactVersion() == null) {
            return new Candidate(method, state.jobId(), state.status(), message, null, null, null);
        }
        return new Candidate(method, state.jobId(), state.status(), message, state.version(), state.artifactVersion(),
                baseUrl(id) + "/plans/" + state.jobId() + "/" + state.artifactVersion());
    }

    private AnalyticsRepository.ReplayArtifact artifact(UUID job) {
        return jobs.replayArtifact(job).orElseThrow(() -> missing("候选方案尚未生成"));
    }

    private Evaluation readEvaluation(AnalyticsJob.Artifact artifact) throws IOException {
        return snapshots.read(paths.attempt(artifact).resolve(RESULT_FILE), Evaluation.class);
    }

    private Input readInput(UUID id) throws IOException {
        return snapshots.read(paths.replay(id).resolve("departures.json"), Input.class);
    }

    private DepartmentConstraints.Inputs readDepartments(Replay replay) throws IOException {
        Path file = paths.replay(replay.id()).resolve(DepartmentConstraints.FILE);
        verifyDigest(file, replay.departmentSha256());
        return json.readValue(file.toFile(), DepartmentConstraints.Inputs.class);
    }

    private List<Review> reviews(UUID id) {
        return jdbc.query("SELECT * FROM recovery_review WHERE case_id = ? ORDER BY reviewed_at, id", this::review, id);
    }

    private Replay requireCase(UUID id, boolean lock) {
        String query = "SELECT * FROM recovery_case WHERE id = ?" + (lock ? " FOR UPDATE" : "");
        return jdbc.query(query, this::replay, id).stream().findFirst().orElseThrow(() -> missing("恢复案例不存在"));
    }

    private RecoveryStrategy requireJob(Replay replay, UUID job) {
        return jdbc.query("SELECT method FROM recovery_candidate WHERE case_id=? AND job_id=?",
                (row,n) -> RecoveryStrategy.valueOf(row.getString(1)), replay.id(), job)
                .stream().findFirst().orElseThrow(() -> missing("该候选方案不属于此案例"));
    }

    private Replay replay(ResultSet row, int index) throws SQLException {
        return new Replay(row.getObject("id", UUID.class), row.getObject("batch_id", UUID.class), row.getString("airport"),
                row.getString("zone_id"), row.getObject("closure_start", LocalDateTime.class),
                row.getObject("closure_end", LocalDateTime.class), row.getString("flight_hash"), row.getString("weather_hash"),
                row.getString("airport_hash"), row.getString("model_hash"), row.getObject("dqn_job", UUID.class),
                row.getObject("fifo_job", UUID.class), row.getObject("source_case_id", UUID.class),
                row.getObject("created_at", OffsetDateTime.class), row.getString("department_input_hash"),
                row.getObject("minimum_departure_spacing_minutes", Integer.class));
    }

    private Review review(ResultSet row, int index) throws SQLException {
        return new Review(row.getObject("id", UUID.class), row.getObject("job_id", UUID.class),
                row.getObject("artifact_version", UUID.class), row.getString("outcome"), row.getString("reviewer"),
                row.getString("note"), row.getObject("reviewed_at", OffsetDateTime.class));
    }

    private static String sha256(Path path) throws IOException {
        try (var input = new DigestInputStream(Files.newInputStream(path), MessageDigest.getInstance("SHA-256"))) {
            input.transferTo(OutputStream.nullOutputStream());
            return HexFormat.of().formatHex(input.getMessageDigest().digest());
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException(unavailable);
        }
    }

    private static void verifyDigest(Path path, String expected) throws IOException {
        if (!sha256(path).equals(expected)) {
            throw new IOException("Replay snapshot changed: " + path.getFileName());
        }
    }

    private static String baseUrl(UUID id) {
        return "/api/recovery/cases/" + id;
    }

    private static ResponseStatusException missing(String message) {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, message);
    }
}
