package com.airline.flights;

import com.airline.flights.FlightInstance.FlightPage;
import com.airline.flights.FlightInstance.ImportRequest;
import com.airline.flights.FlightInstance.ImportResult;
import com.airline.flights.FlightInstance.SourceRecord;
import com.airline.flights.FlightInstance.Status;
import com.airline.flights.FlightInstance.StatusChange;
import com.airline.flights.FlightInstance.StatusRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.security.Principal;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/flight-instances")
class FlightInstanceController {
    private final FlightInstances flights;
    private final FlightRecoveryApplications recoveries;

    FlightInstanceController(FlightInstances flights, FlightRecoveryApplications recoveries) {
        this.flights = flights;
        this.recoveries = recoveries;
    }

    @PostMapping(value = "/source-lookup", consumes = MediaType.APPLICATION_JSON_VALUE)
    List<FlightRecoveryApplications.Match> lookup(@Valid @RequestBody FlightRecoveryApplications.Lookup request) {
        return recoveries.lookup(request);
    }

    @PostMapping(value = "/recovery-applications", consumes = MediaType.APPLICATION_JSON_VALUE)
    FlightRecoveryApplications.Receipt apply(@Valid @RequestBody FlightRecoveryApplications.Command request, Principal principal) {
        return recoveries.apply(request, principal.getName());
    }

    @GetMapping("/{id}/recovery-history")
    List<FlightRecoveryApplications.History> recoveryHistory(@PathVariable UUID id) {
        return recoveries.history(id);
    }

    @PostMapping(value = "/imports", consumes = MediaType.APPLICATION_JSON_VALUE)
    ImportResult importBatch(@Valid @RequestBody ImportRequest request) {
        return flights.importBatch(request);
    }

    @GetMapping
    FlightPage list(@RequestParam(required = false) @Pattern(regexp = "[A-Z][A-Z0-9]{3}") String departureAirport,
                    @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate operatingDate,
                    @RequestParam(required = false) Status status,
                    @RequestParam(defaultValue = "0") @Min(0) int page,
                    @RequestParam(defaultValue = "50") @Min(1) @Max(200) int size) {
        return flights.list(departureAirport, operatingDate, status, page, size);
    }

    @GetMapping("/{id}")
    FlightInstance get(@PathVariable UUID id) {
        return flights.get(id);
    }

    @GetMapping("/{id}/sources")
    List<SourceRecord> sources(@PathVariable UUID id) {
        return flights.sources(id);
    }

    @PatchMapping(value = "/{id}/status", consumes = MediaType.APPLICATION_JSON_VALUE)
    FlightInstance updateStatus(@PathVariable UUID id, @Valid @RequestBody StatusRequest request, Principal principal) {
        return flights.updateStatus(id, request, principal.getName());
    }

    @GetMapping("/{id}/history")
    List<StatusChange> history(@PathVariable UUID id) {
        return flights.history(id);
    }
}
