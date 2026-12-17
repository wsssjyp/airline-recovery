package com.airline.platform.domain.flight.service.recovery;

import lombok.Builder;
import lombok.Data;

import java.util.List;

/**
 * 航班恢复优化方案
 */
@Data
@Builder
public class FlightRecoveryPlan {
    
    // 原始航班号
    private String originalFlightNumber;
    
    // 恢复方案ID
    private String recoveryPlanId;
    
    // 恢复方案类型（1-机型调整, 2-航班合并, 3-机组调整, 4-旅客转接, 5-航班取消）
    private Integer planType;
    
    // 替代航班号（如果涉及）
    private String alternativeFlightNumber;
    
    // 恢复机型
    private String alternativeAircraftType;
    
    // 受影响的旅客数
    private Integer affectedPassengers;
    
    // 需要转接的旅客数
    private Integer passengersToReroute;
    
    // 可用的替代航班列表
    private List<String> alternativeFlights;
    
    // 预计恢复时间（分钟）
    private Integer recoveryTimeMinutes;
    
    // 恢复成本估算（元）
    private Double recoveryCost;
    
    // 旅客质量损失评分（0-100，越低越好）
    private Double passengerImpactScore;
    
    // 恢复方案的综合评分
    private Double overallScore;
    
    // 方案备注
    private String remark;
}
