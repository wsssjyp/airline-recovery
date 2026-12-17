package com.airline.platform.domain.flight.service.predict;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 航班流量预测服务
 * 基于天气预报和历史数据构建24小时流量预测模型
 */
public interface FlowPredictionService {
    
    /**
     * 预测指定机场的流量
     * @param airportCode 机场代码
     * @param startTime 预测开始时间
     * @param endTime 预测结束时间
     * @return 流量预测结果
     */
    FlowPredictionResult predictAirportFlow(String airportCode, LocalDateTime startTime, LocalDateTime endTime);
    
    /**
     * 批量预测航班流量
     * @param airportCodes 机场代码列表
     * @param startTime 预测开始时间
     * @param endTime 预测结束时间
     * @return 流量预测结果列表
     */
    List<FlowPredictionResult> batchPredictFlow(List<String> airportCodes, LocalDateTime startTime, LocalDateTime endTime);
    
    /**
     * 获取24小时流量预测
     * @param airportCode 机场代码
     * @return 24小时分小时的流量预测
     */
    List<FlowPredictionResult> predict24HourFlow(String airportCode);
    
    /**
     * 获取流量预警等级
     * @param utilization 容量利用率
     * @return 预警等级（1-5）
     */
    Integer getFlowAlertLevel(Double utilization);
}
