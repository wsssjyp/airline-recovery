package com.airline.platform.domain.flight.service.simulation;

import lombok.Builder;
import lombok.Data;
import java.time.LocalDateTime;

/**
 * 航班运行态势推演结果
 */
@Data
@Builder
public class FlightStatusSimulationResult {
    
    // 航班号
    private String flightNumber;
    
    // 推演时间
    private LocalDateTime simulationTime;
    
    // 计划起飞时间
    private LocalDateTime scheduledDeparture;
    
    // 推演起飞时间
    private LocalDateTime simulatedDeparture;
    
    // 计划到达时间
    private LocalDateTime scheduledArrival;
    
    // 推演到达时间
    private LocalDateTime simulatedArrival;
    
    // 预计延误分钟数
    private Integer delayMinutes;
    
    // 运行状态（0-正常, 1-延误, 2-取消, 3-已起飞, 4-已降落）
    private Integer status;
    
    // 当前位置（如可能）
    private String currentLocation;
    
    // 推演场景（正常运行、突发停止起降、大面积取消等）
    private String scenario;
    
    // 影响因素（天气、空中管制、机械故障等）
    private String impactFactors;
    
    // 推演信度（0-100%）
    private Double confidence;
}
