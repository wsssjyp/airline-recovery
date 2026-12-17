package com.airline.platform.domain.flight.controller;

import com.airline.platform.common.api.ApiResponse;
import com.airline.platform.common.api.PageResponse;
import com.airline.platform.domain.flight.dto.FlightCreateRequest;
import com.airline.platform.domain.flight.dto.FlightResponse;
import com.airline.platform.domain.flight.service.FlightService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.util.List;

@RestController
@RequestMapping("/api/v1/flights")
@RequiredArgsConstructor
public class FlightController {
    
    private final FlightService flightService;
    
    @PostMapping
    public ResponseEntity<ApiResponse<FlightResponse>> create(@Valid @RequestBody FlightCreateRequest request) {
        FlightResponse created = flightService.create(request);
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiResponse.ok("Created", created));
    }
    
    @GetMapping("/{flightNumber}")
    public ApiResponse<FlightResponse> getById(@PathVariable String flightNumber) {
        return ApiResponse.ok(flightService.getById(flightNumber));
    }
    
    @GetMapping
    public ApiResponse<PageResponse<FlightResponse>> list(
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size
    ) {
        Pageable pageable = PageRequest.of(page, size);
        Page<FlightResponse> result = flightService.list(pageable);
        return ApiResponse.ok(PageResponse.from(result));
    }
    
    @PutMapping("/{flightNumber}")
    public ApiResponse<FlightResponse> update(
            @PathVariable String flightNumber,
            @Valid @RequestBody FlightCreateRequest request
    ) {
        return ApiResponse.ok(flightService.update(flightNumber, request));
    }
    
    @DeleteMapping("/{flightNumber}")
    public ResponseEntity<Void> delete(@PathVariable String flightNumber) {
        flightService.delete(flightNumber);
        return ResponseEntity.noContent().build();
    }
    
    // 航线查询
    @GetMapping("/route")
    public ApiResponse<List<FlightResponse>> findByRoute(
            @RequestParam String origin,
            @RequestParam String destination
    ) {
        return ApiResponse.ok(flightService.findByRoute(origin, destination));
    }
    
    // 按起点查询
    @GetMapping("/origin/{origin}")
    public ApiResponse<PageResponse<FlightResponse>> findByOrigin(
            @PathVariable String origin,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size
    ) {
        Pageable pageable = PageRequest.of(page, size);
        Page<FlightResponse> result = flightService.findByOrigin(origin, pageable);
        return ApiResponse.ok(PageResponse.from(result));
    }
    
    // 按终点查询
    @GetMapping("/destination/{destination}")
    public ApiResponse<PageResponse<FlightResponse>> findByDestination(
            @PathVariable String destination,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size
    ) {
        Pageable pageable = PageRequest.of(page, size);
        Page<FlightResponse> result = flightService.findByDestination(destination, pageable);
        return ApiResponse.ok(PageResponse.from(result));
    }
    
    // 查询延误航班
    @GetMapping("/delayed")
    public ApiResponse<PageResponse<FlightResponse>> findDelayedFlights(
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size
    ) {
        Pageable pageable = PageRequest.of(page, size);
        Page<FlightResponse> result = flightService.findDelayedFlights(pageable);
        return ApiResponse.ok(PageResponse.from(result));
    }
}
