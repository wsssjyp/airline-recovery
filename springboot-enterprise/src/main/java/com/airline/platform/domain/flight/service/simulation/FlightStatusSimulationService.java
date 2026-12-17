package com.airline.platform.domain.flight.service.simulation;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 航班运行态势推演服务
 * 
 * 依托流量预测模型，结合实时航班运行数据，构建未来24小时航班运行状态仿真推演模型。
 * 能够实时推演不同场景下（正常运行、突发停止起降、大面积取消等）航班的起降时间、延误时长等，
 * 直观呈现航班运行态势。
 */
public interface FlightStatusSimulationService {
    
    /**
     * 推演单个航班的运行状态（未来24小时）
     * @param flightNumber 航班号
     * @return 航班运行态势推演结果
     */
    FlightStatusSimulationResult simulateFlight(String flightNumber);
    
    /**
     * 推演航班在特定场景下的运行状态
     * @param flightNumber 航班号
     * @param scenario 场景（如：正常运行、突发停止起降、大面积取消）
     * @return 航班运行态势推演结果
     */
    FlightStatusSimulationResult simulateFlightByScenario(String flightNumber, String scenario);
    
    /**
     * 批量推演航班列表的运行状态
     * @param flightNumbers 航班号列表
     * @return 航班运行态势推演结果列表
     */
    List<FlightStatusSimulationResult> batchSimulateFlights(List<String> flightNumbers);
    
    /**
     * 推演特定航线的运行态势
     * @param origin 出发地
     * @param destination 目的地
     * @return 航班运行态势推演结果列表
     */
    List<FlightStatusSimulationResult> simulateRoute(String origin, String destination);
    
    /**
     * 推演特定时间段的所有航班运行态势
     * @param startTime 开始时间
     * @param endTime 结束时间
     * @return 航班运行态势推演结果列表
     */
    List<FlightStatusSimulationResult> simulateTimeRange(LocalDateTime startTime, LocalDateTime endTime);
    
    /**
     * 获取所有支持的推演场景
     * @return 场景列表
     */
    List<String> getAvailableScenarios();
}
