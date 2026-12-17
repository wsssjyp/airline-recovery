package com.airline.platform.domain.flight.service.recovery;

import java.util.List;

/**
 * 航班恢复优化服务
 * 
 * 基于流量预测与态势推演，全面考量飞机调配、机组排班以及旅客行程安排之间的耦合关系，
 * 构建以最小化航空公司综合成本（涵盖运营成本、赔偿成本等）与旅客质量损失（延误时间、
 * 中转次数增加等）为目标的协同恢复数学模型。
 */
public interface FlightRecoveryService {
    
    /**
     * 为单个受影响航班生成恢复方案
     * @param flightNumber 航班号
     * @return 多个恢复方案列表，按评分排序
     */
    List<FlightRecoveryPlan> generateRecoveryPlans(String flightNumber);
    
    /**
     * 生成最优恢复方案
     * @param flightNumber 航班号
     * @return 最优恢复方案
     */
    FlightRecoveryPlan generateOptimalPlan(String flightNumber);
    
    /**
     * 批量生成多个航班的恢复方案
     * @param flightNumbers 航班号列表
     * @return 恢复方案列表
     */
    List<FlightRecoveryPlan> batchGeneratePlans(List<String> flightNumbers);
    
    /**
     * 评估恢复方案的可行性
     * @param plan 恢复方案
     * @return 可行性评分（0-100）
     */
    Integer evaluateRecoveryFeasibility(FlightRecoveryPlan plan);
    
    /**
     * 计算恢复方案的综合成本
     * @param plan 恢复方案
     * @return 综合成本（运营成本 + 赔偿成本 + 旅客损失）
     */
    Double calculateComprehensiveCost(FlightRecoveryPlan plan);
    
    /**
     * 执行恢复方案
     * @param plan 恢复方案
     * @return 执行结果
     */
    Boolean executeRecoveryPlan(FlightRecoveryPlan plan);
    
    /**
     * 获取恢复方案的约束条件
     * @return 约束条件列表（飞机维修计划、机组工作时间限制、旅客特殊需求等）
     */
    List<String> getRecoveryConstraints();
}
