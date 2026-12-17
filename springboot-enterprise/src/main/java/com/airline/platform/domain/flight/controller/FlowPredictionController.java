package com.airline.platform.domain.flight.controller;

import com.airline.platform.common.api.ApiResponse;
import com.airline.platform.common.api.PageResponse;
import com.airline.platform.domain.flight.service.predict.FlowPredictionResult;
import com.airline.platform.domain.flight.service.predict.FlowPredictionService;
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
 * 航班流量预测API
 */
@RestController
@RequestMapping("/api/v1/flow-prediction")
@RequiredArgsConstructor
public class FlowPredictionController {
    
    private final FlowPredictionService flowPredictionService;
    
    /**
     * 预测指定机场的流量
     * GET /api/v1/flow-prediction/{airportCode}
     */
    @GetMapping("/{airportCode}")
    public ApiResponse<FlowPredictionResult> predictAirportFlow(
            @PathVariable String airportCode,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime startTime,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime endTime) {
        FlowPredictionResult result = flowPredictionService.predictAirportFlow(airportCode, startTime, endTime);
        return ApiResponse.ok("Flow prediction completed", result);
    }
    
    /**
     * 批量预测航班流量
     * POST /api/v1/flow-prediction/batch
     */
    @PostMapping("/batch")
    public ApiResponse<List<FlowPredictionResult>> batchPredictFlow(
            @RequestParam List<String> airportCodes,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime startTime,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) LocalDateTime endTime) {
        List<FlowPredictionResult> results = flowPredictionService.batchPredictFlow(airportCodes, startTime, endTime);
        return ApiResponse.ok("Batch flow prediction completed", results);
    }
    
    /**
     * 获取24小时流量预测
     * GET /api/v1/flow-prediction/{airportCode}/24-hour
     */
    @GetMapping("/{airportCode}/24-hour")
    public ApiResponse<List<FlowPredictionResult>> predict24HourFlow(
            @PathVariable String airportCode) {
        List<FlowPredictionResult> results = flowPredictionService.predict24HourFlow(airportCode);
        return ApiResponse.ok("24-hour flow prediction completed", results);
    }
    
    /**
     * 获取流量预警等级
     * GET /api/v1/flow-prediction/alert-level
     */
    @GetMapping("/alert-level")
    public ApiResponse<Integer> getFlowAlertLevel(
            @RequestParam Double utilization) {
        Integer alertLevel = flowPredictionService.getFlowAlertLevel(utilization);
        return ApiResponse.ok("Alert level determined", alertLevel);
    }
}
