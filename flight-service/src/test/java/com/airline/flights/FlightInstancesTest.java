package com.airline.flights;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "spring.datasource.url=${FLIGHT_TEST_DB_URL:jdbc:h2:mem:flight-test;MODE=PostgreSQL;DB_CLOSE_DELAY=-1}",
        "spring.datasource.username=${FLIGHT_TEST_DB_USERNAME:sa}",
        "spring.datasource.password=${FLIGHT_TEST_DB_PASSWORD:}",
        "spring.security.user.name=operator",
        "spring.security.user.password=test-password"
})
@AutoConfigureMockMvc
class FlightInstancesTest {
    private static final String FLIGHTS = "/api/v1/flight-instances";
    private static final String AUTHORIZATION = "Basic b3BlcmF0b3I6dGVzdC1wYXNzd29yZA==";

    @Autowired private MockMvc mvc;
    @Autowired private ObjectMapper json;
    @Autowired private JdbcClient jdbc;
    @Autowired private FlightRecoveryOutbox outbox;

    @Test
    void sameNumberOnDifferentDaysHasIndependentVersionAndHistory() throws Exception {
        String payload = batch("history", row("a", "2025-05-24"), row("b", "2025-05-25"));
        importBatch(payload).andExpect(status().isOk()).andExpect(jsonPath("$.created").value(2));

        String first = findId("2025-05-24");
        String second = findId("2025-05-25");
        assertThat(first).isNotEqualTo(second);

        change(first, 0, "DELAYED").andExpect(status().isOk()).andExpect(jsonPath("$.version").value(1));
        change(first, 0, "CANCELLED").andExpect(status().isConflict());
        change(first, 1, "DELAYED").andExpect(status().isOk()).andExpect(jsonPath("$.version").value(1));
        mvc.perform(authenticated(get(FLIGHTS + "/" + second)))
                .andExpect(jsonPath("$.status").value("SCHEDULED")).andExpect(jsonPath("$.version").value(0));
        mvc.perform(authenticated(get(FLIGHTS + "/" + first + "/history")))
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].previousStatus").value("SCHEDULED"))
                .andExpect(jsonPath("$[0].actor").value("operator"));

        importBatch(payload).andExpect(status().isOk()).andExpect(jsonPath("$.reused").value(2));
        mvc.perform(authenticated(get(FLIGHTS + "/" + first))).andExpect(jsonPath("$.status").value("DELAYED"));
        mvc.perform(authenticated(get(FLIGHTS).param("operatingDate", "2025-05-24")
                        .param("status", "DELAYED").param("size", "1")))
                .andExpect(jsonPath("$.items[0].id").value(first)).andExpect(jsonPath("$.hasNext").value(false));
    }

    @Test
    void conflictingImportRollsBackTheWholeRequest() throws Exception {
        importBatch(batch("atomic", row("z", "2025-04-01"))).andExpect(status().isOk());
        importBatch(batch("atomic", row("a", "2025-04-02"), row("z", "2025-04-02")))
                .andExpect(status().isConflict());
        mvc.perform(authenticated(get(FLIGHTS).param("operatingDate", "2025-04-02")))
                .andExpect(jsonPath("$.items.length()").value(0));
    }

    @Test
    void stableExternalIdentityLinksBatchesAndPreservesHistory() throws Exception {
        String first = batch("cross-source-old", row("csv-line-1", "2025-07-01"));
        importBatch(first).andExpect(status().isOk()).andExpect(jsonPath("$.created").value(1));
        String id = findId("2025-07-01");
        change(id, 0, "DELAYED").andExpect(status().isOk());

        String oldRecordWithIdentity = withExternalIdentity(first);
        String newRecord = withExternalIdentity(batch("cross-source-new", row("csv-line-9", "2025-07-01")));
        importBatch(oldRecordWithIdentity).andExpect(status().isOk()).andExpect(jsonPath("$.reused").value(1));
        importBatch(newRecord).andExpect(status().isOk()).andExpect(jsonPath("$.reused").value(1));
        importBatch(newRecord.replace("ZBAA", "ZSPD")).andExpect(status().isConflict());

        assertThat(findId("2025-07-01")).isEqualTo(id);
        mvc.perform(authenticated(get(FLIGHTS + "/" + id + "/sources")))
                .andExpect(jsonPath("$.length()").value(2))
                .andExpect(jsonPath("$[0].sourceRecordId").value("csv-line-9"));
        mvc.perform(authenticated(get(FLIGHTS + "/" + id + "/history")))
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].status").value("DELAYED"));
    }

    @Test
    void concurrentRequestsReuseOneInstanceAndRejectStaleWrites() throws Exception {
        String payload = batch("concurrent", row("same", "2025-06-01"));
        var threads = Executors.newFixedThreadPool(2);
        try {
            Callable<MvcResult> submit = () -> importBatch(payload).andExpect(status().isOk()).andReturn();
            var imports = threads.invokeAll(List.of(submit, submit), 15, TimeUnit.SECONDS);
            int created = 0;
            for (var result : imports) {
                created += json.readTree(result.get().getResponse().getContentAsString()).get("created").asInt();
            }
            assertThat(created).isEqualTo(1);
            String id = findId("2025-06-01");
            Callable<MvcResult> update = () -> change(id, 0, "DELAYED").andReturn();
            var writes = threads.invokeAll(List.of(update, update), 15, TimeUnit.SECONDS);
            assertThat(writes.get(0).get().getResponse().getStatus())
                    .isIn(200, 409)
                    .isNotEqualTo(writes.get(1).get().getResponse().getStatus());
        } finally {
            threads.shutdownNow();
        }
    }

    @Test
    void requiresAuthenticationAndValidInput() throws Exception {
        mvc.perform(get(FLIGHTS)).andExpect(status().isUnauthorized());
        mvc.perform(authenticated(get(FLIGHTS).param("size", "1000")))
                .andExpect(status().isBadRequest());
        importBatch(batch("invalid", row("a", "2025-05-24").replace("ZGGG", "CAN")))
                .andExpect(status().isBadRequest());
        mvc.perform(authenticated(post(FLIGHTS + "/imports"))
                        .contentType("application/json").content(batch("browser", row("a", "2025-05-24"))))
                .andExpect(status().isForbidden());
    }

    @Test
    void recoveryApplicationRollsBackOnStaleVersionAndReusesCommittedReceipt() throws Exception {
        String batch = batch("recovery-atomic", row("one", "2025-08-01"), row("two", "2025-08-02"));
        importBatch(batch).andExpect(status().isOk());
        String one = findId("2025-08-01");
        String two = findId("2025-08-02");
        String updatedLast = UUID.fromString(one).compareTo(UUID.fromString(two)) < 0 ? two : one;
        String other = updatedLast.equals(one) ? two : one;
        change(updatedLast, 0, "DELAYED").andExpect(status().isOk());

        UUID caseId = UUID.randomUUID();
        UUID artifact = UUID.randomUUID();
        String command = """
                {"caseId":"%s","artifactVersion":"%s","changes":[
                {"flightId":"%s","expectedVersion":0,"recoveryDeparture":"2025-08-03T01:00:00+08:00"},
                {"flightId":"%s","expectedVersion":%d,"recoveryDeparture":"2025-08-03T02:00:00+08:00"}]}
                """;
        apply(command.formatted(caseId, artifact, other, updatedLast, 0)).andExpect(status().isConflict());
        assertThat(outbox.claim()).isEmpty();
        mvc.perform(authenticated(get(FLIGHTS + "/" + other))).andExpect(jsonPath("$.version").value(0));
        mvc.perform(authenticated(get(FLIGHTS + "/" + other + "/recovery-history")))
                .andExpect(jsonPath("$.length()").value(0));

        String body = command.formatted(caseId, artifact, other, updatedLast, 1);
        var first = apply(body).andExpect(status().isOk()).andExpect(jsonPath("$.appliedFlights").value(2)).andReturn();
        var repeated = apply(body).andExpect(status().isOk()).andReturn();
        assertThat(json.readTree(first.getResponse().getContentAsString()))
                .isEqualTo(json.readTree(repeated.getResponse().getContentAsString()));
        apply(body.replace("T02:00:00", "T03:00:00")).andExpect(status().isConflict());
        mvc.perform(authenticated(get(FLIGHTS + "/" + other + "/recovery-history")))
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].artifactVersion").value(artifact.toString()));

        var firstDelivery = outbox.claim().orElseThrow();
        assertThat(firstDelivery.caseId()).isEqualTo(caseId);
        assertThat(outbox.event(caseId).adjustments()).hasSize(2);
        assertThat(outbox.claim()).isEmpty();
        outbox.retry(firstDelivery, "transport");
        assertThat(outbox.claim()).isEmpty();
        jdbc.sql("UPDATE flight_recovery_outbox SET next_attempt = CURRENT_TIMESTAMP WHERE case_id = ?")
                .param(caseId).update();
        var interrupted = outbox.claim().orElseThrow();
        assertThat(interrupted.attempt()).isEqualTo(2);
        jdbc.sql("UPDATE flight_recovery_outbox SET lease_until = CURRENT_TIMESTAMP WHERE case_id = ?")
                .param(caseId).update();
        var takenOver = outbox.claim().orElseThrow();
        assertThat(takenOver.attempt()).isEqualTo(3);
        outbox.delivered(interrupted);
        assertThat(jdbc.sql("SELECT COUNT(*) FROM flight_recovery_outbox WHERE delivered_at IS NOT NULL")
                .query(Long.class).single()).isZero();
        outbox.delivered(takenOver);
        assertThat(outbox.claim()).isEmpty();
    }

    private String findId(String date) throws Exception {
        var response = mvc.perform(authenticated(get(FLIGHTS).param("departureAirport", "ZGGG")
                        .param("operatingDate", date)))
                .andExpect(status().isOk()).andExpect(jsonPath("$.items.length()").value(1)).andReturn();
        return json.readTree(response.getResponse().getContentAsString()).get("items").get(0).get("id").asText();
    }

    private ResultActions importBatch(String body) throws Exception {
        return mvc.perform(authenticated(post(FLIGHTS + "/imports"))
                .header("X-Requested-With", "XMLHttpRequest").contentType("application/json").content(body));
    }

    private ResultActions apply(String body) throws Exception {
        return mvc.perform(authenticated(post(FLIGHTS + "/recovery-applications"))
                .header("X-Requested-With", "XMLHttpRequest").contentType("application/json").content(body));
    }

    private ResultActions change(String id, long version, String status) throws Exception {
        return mvc.perform(authenticated(patch(FLIGHTS + "/" + id + "/status"))
                .header("X-Requested-With", "XMLHttpRequest").contentType("application/json").content("""
                        {"expectedVersion": %d, "status": "%s", "reason": "weather"}
                        """.formatted(version, status)));
    }

    private static MockHttpServletRequestBuilder authenticated(MockHttpServletRequestBuilder request) {
        return request.header("Authorization", AUTHORIZATION);
    }

    private static String batch(String name, String... rows) {
        return """
                {"sourceBatch":"%s","flights":[%s]}
                """.formatted(name, String.join(",", rows));
    }

    private static String row(String sourceId, String date) {
        return """
                {"sourceRecordId":"%s","flightNumber":"CZ0347","departureAirport":"ZGGG",
                 "arrivalAirport":"ZBAA","scheduledDeparture":"%sT00:30:00+08:00"}
                """.formatted(sourceId, date);
    }

    private static String withExternalIdentity(String payload) {
        return payload.replace("\"flights\":", "\"sourceSystem\":\"scheduling\",\"flights\":")
                .replace("\"flightNumber\":", "\"externalFlightId\":\"stable-42\",\"flightNumber\":");
    }
}
