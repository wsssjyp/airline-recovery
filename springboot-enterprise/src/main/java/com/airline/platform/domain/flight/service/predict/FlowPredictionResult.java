package com.airline.platform.domain.flight.service.predict;

import lombok.Builder;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 流量预测模型输出
 */
@Data
@Builder
public class FlowPredictionResult {
    
    // 预测机场代码
    private String airportCode;
    
    // 预测时间
    private LocalDateTime forecastTime;
    
    // 预测出发航班数
    private Integer predictedDepartures;
    
    // 预测到达航班数
    private Integer predictedArrivals;
    
    // 预测总流量
    private Integer predictedTotalFlow;
    
    // 天气影响等级（1-5, 5最严重）
    private Integer weatherSeverity;
    
    // 预测容量利用率
    private Double capacityUtilization;
    
    // 预测延误率
    private Double delayRate;
    
    // 预测备注
    private String remark;
}
