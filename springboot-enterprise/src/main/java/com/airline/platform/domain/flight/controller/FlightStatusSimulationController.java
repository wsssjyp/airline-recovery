package com.airline.platform.domain.flight.controller;

import com.airline.platform.common.api.ApiResponse;
import com.airline.platform.domain.flight.service.simulation.FlightStatusSimulationResult;
import com.airline.platform.domain.flight.service.simulation.FlightStatusSimulationService;
import lombok.RequiredArgsConstructor;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 航班运行态势推演API
 */
@RestController
@RequestMapping("/api/v1/flight-simulation")
@RequiredArgsConstructor
public class FlightStatusSimulationController {
    
    private final FlightStatusSimulationService flightStatusSimulationService;
    
    /**
     * 推演单个航班的运行状态（未来24小时）
     * GET /api/v1/flight-simulation/{flightNumber}
     */
    @GetMapping("/{flightNumber}")
    public ApiResponse<FlightStatusSimulationResult> simulateFlight(
            @PathVariable String flightNumber) {
        FlightStatusSimulationResult result = flightStatusSimulationService.simulateFlight(flightNumber);
        return ApiResponse.ok("Flight simulation completed", result);
    }
    
    /**
     * 推演航班在特定场景下的运行状态
     * GET /api/v1/flight-simulation/{flightNumber}/scenario
     */
    @GetMapping("/{flightNumber}/scenario")
    public ApiResponse<FlightStatusSimulationResult> simulateFlightByScenario(
            @PathVariable String flightNumber,
            @RequestParam String scenario) {
        FlightStatusSimulationResult result = flightStatusSimulationService.simulateFlightByScenario(flightNumber, scenario);
        return ApiResponse.ok("Flight simulation by scenario completed", result);
    }
    
    /**
     * 批量推演航班列表的运行状态
     * POST /api/v1/flight-simulation/batch
     */
    @PostMapping("/batch")
    public ApiResponse<List<FlightStatusSimulationResult>> batchSimulateFlights(
            @RequestParam List<String> flightNumbers) {
        List<FlightStatusSimulationResult> results = flightStatusSimulationService.batchSimulateFlights(flightNumbers);
        return ApiResponse.ok("Batch flight simulation completed", results);
    }
    
    /**
     * 推演特定航线的运行态势
     * GET /api/v1/flight-simulation/route
     */
    @GetMapping("/route")
    public ApiResponse<List<FlightStatusSimulationResult>> simulateRoute(
            @RequestParam String origin,
            @RequestParam String destination) {
        List<FlightStatusSimulationResult> results = flightStatusSimulationService.simulateRoute(origin, destination);
        return ApiResponse.ok("Route simulation completed", results);
    }
    
    /**
     * 推演特定时间段的所有航班运行态势
     * GET /api/v1/flight-simulation/time-range
     */
    @GetMapping("/time-range")
    public ApiResponse<List<FlightStatusSimulationResult>> simulateTimeRange(
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime startTime,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime endTime) {
        List<FlightStatusSimulationResult> results = flightStatusSimulationService.simulateTimeRange(startTime, endTime);
        return ApiResponse.ok("Time range simulation completed", results);
    }
    
    /**
     * 获取所有支持的推演场景
     * GET /api/v1/flight-simulation/scenarios
     */
    @GetMapping("/scenarios")
    public ApiResponse<List<String>> getAvailableScenarios() {
        List<String> scenarios = flightStatusSimulationService.getAvailableScenarios();
        return ApiResponse.ok("Available scenarios retrieved", scenarios);
    }
}
