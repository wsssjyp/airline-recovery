package com.airline.platform.domain.flight.service.simulation;

import com.airline.platform.domain.flight.repository.FlightRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.List;

/**
 * 航班运行态势推演服务实现
 * 
 * 实现基于以下方法：
 * 1. 仿真推演不同场景下的航班起降时间、延误时长等
 * 2. 直观呈现航班运行态势
 * 3. 实时预警和决策支持
 */
@Service
@RequiredArgsConstructor
@Transactional(readOnly = true)
public class FlightStatusSimulationServiceImpl implements FlightStatusSimulationService {
    
    private final FlightRepository flightRepository;
    
    private static final List<String> SCENARIOS = Arrays.asList(
            "NORMAL",           // 正常运行
            "EMERGENCY_STOP",   // 突发停止起降
            "MASS_CANCELLATION", // 大面积取消
            "WEATHER_IMPACT",   // 恶劣天气影响
            "ATC_RESTRICTION",  // 空中管制限制
            "MECHANICAL_FAILURE" // 机械故障
    );
    
    @Override
    public FlightStatusSimulationResult simulateFlight(String flightNumber) {
        return simulateFlightByScenario(flightNumber, "NORMAL");
    }
    
    @Override
    public FlightStatusSimulationResult simulateFlightByScenario(String flightNumber, String scenario) {
        // TODO: 实际应该：
        // 1. 获取航班实时数据
        // 2. 获取天气预报数据
        // 3. 运用仿真模型计算推演结果
        // 4. 生成多个时间点的态势演变
        
        // 框架实现：模拟推演结果
        LocalDateTime now = LocalDateTime.now();
        int delayMinutes = getScenarioDelay(scenario);
        
        return FlightStatusSimulationResult.builder()
                .flightNumber(flightNumber)
                .simulationTime(now)
                .scheduledDeparture(now.plusHours(2))
                .simulatedDeparture(now.plusHours(2).plusMinutes(delayMinutes))
                .scheduledArrival(now.plusHours(5))
                .simulatedArrival(now.plusHours(5).plusMinutes(delayMinutes))
                .delayMinutes(delayMinutes)
                .status(delayMinutes > 0 ? 1 : 0)  // 0-正常, 1-延误
                .currentLocation("Gate A10")
                .scenario(scenario)
                .impactFactors(getScenarioImpactFactors(scenario))
                .confidence(0.85)
                .build();
    }
    
    @Override
    public List<FlightStatusSimulationResult> batchSimulateFlights(List<String> flightNumbers) {
        return flightNumbers.stream()
                .map(this::simulateFlight)
                .toList();
    }
    
    @Override
    public List<FlightStatusSimulationResult> simulateRoute(String origin, String destination) {
        // TODO: 查询该航线所有航班并推演
        return flightRepository.findByOriginAndDestination(origin, destination)
                .stream()
                .map(flight -> simulateFlight(flight.getFlightNumber()))
                .toList();
    }
    
    @Override
    public List<FlightStatusSimulationResult> simulateTimeRange(LocalDateTime startTime, LocalDateTime endTime) {
        // TODO: 查询时间范围内所有航班并推演
        return List.of();  // 框架实现
    }
    
    @Override
    public List<String> getAvailableScenarios() {
        return SCENARIOS;
    }
    
    /**
     * 根据场景计算延误时间
     */
    private Integer getScenarioDelay(String scenario) {
        return switch (scenario) {
            case "NORMAL" -> 0;
            case "WEATHER_IMPACT" -> 30;  // 30分钟延误
            case "ATC_RESTRICTION" -> 45;
            case "EMERGENCY_STOP" -> 120;  // 2小时延误
            case "MASS_CANCELLATION" -> -1;  // 取消
            default -> 15;
        };
    }
    
    /**
     * 根据场景获取影响因素
     */
    private String getScenarioImpactFactors(String scenario) {
        return switch (scenario) {
            case "NORMAL" -> "No impact factors";
            case "WEATHER_IMPACT" -> "Thunderstorm, visibility low";
            case "ATC_RESTRICTION" -> "Air traffic congestion";
            case "EMERGENCY_STOP" -> "Runway closure, emergency situation";
            case "MASS_CANCELLATION" -> "Major weather disruption";
            default -> "Unknown factors";
        };
    }
}
