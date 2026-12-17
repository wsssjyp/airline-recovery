package com.airline.platform;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;

import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "AIRLINE_RECOVERY_EVENTS_TOKEN=test-events",
        "spring.datasource.url=jdbc:h2:mem:platform-events;MODE=PostgreSQL;DB_CLOSE_DELAY=-1",
        "spring.flyway.enabled=true",
        "spring.jpa.hibernate.ddl-auto=validate"
})
@ActiveProfiles("test")
@AutoConfigureMockMvc
class PlatformApplicationTests {

    @Autowired
    MockMvc mvc;

    @Test
    void contextLoads() {
    }

    @Test
    void internalEventRequiresItsOwnTokenAndAnApprovedCase() throws Exception {
        UUID id = UUID.randomUUID();
        String body = """
                {"eventId":"%s","caseId":"%s","artifactVersion":"%s","appliedAt":"2025-05-24T12:00:00Z",
                 "adjustments":[{"flightId":"%s","version":1,"recoveryDeparture":"2025-05-24T12:30:00Z"}]}
                """.formatted(id, id, id, id);
        String path = "/internal/recovery/application-events";
        mvc.perform(post(path).contentType("application/json").content(body))
                .andExpect(status().isUnauthorized());
        mvc.perform(post(path).header("Authorization", "Bearer test-events").contentType("application/json").content(body))
                .andExpect(status().isConflict());
    }
}
