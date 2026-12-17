package com.airline.platform.domain.flight.controller;

import com.airline.platform.common.api.ApiResponse;
import com.airline.platform.domain.flight.service.recovery.FlightRecoveryPlan;
import com.airline.platform.domain.flight.service.recovery.FlightRecoveryService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 航班恢复优化API
 */
@RestController
@RequestMapping("/api/v1/flight-recovery")
@RequiredArgsConstructor
public class FlightRecoveryController {
    
    private final FlightRecoveryService flightRecoveryService;
    
    /**
     * 为单个受影响航班生成恢复方案
     * GET /api/v1/flight-recovery/{flightNumber}/plans
     */
    @GetMapping("/{flightNumber}/plans")
    public ApiResponse<List<FlightRecoveryPlan>> generateRecoveryPlans(
            @PathVariable String flightNumber) {
        List<FlightRecoveryPlan> plans = flightRecoveryService.generateRecoveryPlans(flightNumber);
        return ApiResponse.ok("Recovery plans generated", plans);
    }
    
    /**
     * 生成最优恢复方案
     * GET /api/v1/flight-recovery/{flightNumber}/optimal-plan
     */
    @GetMapping("/{flightNumber}/optimal-plan")
    public ApiResponse<FlightRecoveryPlan> generateOptimalPlan(
            @PathVariable String flightNumber) {
        FlightRecoveryPlan plan = flightRecoveryService.generateOptimalPlan(flightNumber);
        return ApiResponse.ok("Optimal recovery plan generated", plan);
    }
    
    /**
     * 批量生成多个航班的恢复方案
     * POST /api/v1/flight-recovery/batch-plans
     */
    @PostMapping("/batch-plans")
    public ApiResponse<List<FlightRecoveryPlan>> batchGeneratePlans(
            @RequestParam List<String> flightNumbers) {
        List<FlightRecoveryPlan> plans = flightRecoveryService.batchGeneratePlans(flightNumbers);
        return ApiResponse.ok("Batch recovery plans generated", plans);
    }
    
    /**
     * 评估恢复方案的可行性
     * POST /api/v1/flight-recovery/evaluate
     */
    @PostMapping("/evaluate")
    public ApiResponse<Integer> evaluateRecoveryFeasibility(
            @RequestBody FlightRecoveryPlan plan) {
        Integer feasibilityScore = flightRecoveryService.evaluateRecoveryFeasibility(plan);
        return ApiResponse.ok("Recovery plan feasibility evaluated", feasibilityScore);
    }
    
    /**
     * 计算恢复方案的综合成本
     * POST /api/v1/flight-recovery/calculate-cost
     */
    @PostMapping("/calculate-cost")
    public ApiResponse<Double> calculateComprehensiveCost(
            @RequestBody FlightRecoveryPlan plan) {
        Double cost = flightRecoveryService.calculateComprehensiveCost(plan);
        return ApiResponse.ok("Comprehensive cost calculated", cost);
    }
    
    /**
     * 执行恢复方案
     * POST /api/v1/flight-recovery/execute
     */
    @PostMapping("/execute")
    public ApiResponse<Boolean> executeRecoveryPlan(
            @RequestBody FlightRecoveryPlan plan) {
        Boolean success = flightRecoveryService.executeRecoveryPlan(plan);
        return ApiResponse.ok("Recovery plan executed", success);
    }
    
    /**
     * 获取恢复方案的约束条件
     * GET /api/v1/flight-recovery/constraints
     */
    @GetMapping("/constraints")
    public ApiResponse<List<String>> getRecoveryConstraints() {
        List<String> constraints = flightRecoveryService.getRecoveryConstraints();
        return ApiResponse.ok("Recovery constraints retrieved", constraints);
    }
}
